"""Versioned map candidate intake and deterministic compilation."""

import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from osm_roadnet import compile_segment
from neighborhood_compile import compile_neighborhood
from roadnet import RoadnetError, compile_roadnet


ARTIFACTS = {"road.xml", "od.xml", "manifest.json"}


class MapJobs:
    def __init__(self, root):
        self.root = Path(root)

    def submit(self, request):
        allowed = {"region", "source", "prompt", "candidate"}
        if not isinstance(request, dict) or not request or set(request) - allowed:
            raise ValueError("Expected region, source, prompt or candidate")
        for field in ("region", "source", "prompt"):
            if field in request and (not isinstance(request[field], str) or not 1 <= len(request[field].strip()) <= 2000):
                raise ValueError(f"{field}: expected text with 1..2000 characters")
        job_id = uuid4().hex
        has_candidate = "candidate" in request
        status = {"api_version": "1", "job_id": job_id, "status": "not_configured",
                  "input": {key: request[key] for key in ("region", "source", "prompt") if key in request},
                  "candidate": request.get("candidate"), "provenance": {"source": "submitted" if has_candidate else None,
                                                                        "confidence": None},
                  "issues": [], "artifacts": {}}
        self.root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.root, prefix="stage-") as temp:
            stage = Path(temp) / "job"
            stage.mkdir()
            if has_candidate:
                try:
                    compile_roadnet(request["candidate"], stage)
                except RoadnetError as error:
                    status.update(status="invalid", issues=[{"message": str(error)}])
                else:
                    status.update(status="compiled", artifacts={
                        name: f"/api/v1/map-jobs/{job_id}/artifacts/{name}" for name in sorted(ARTIFACTS)})
                    report = json.loads((stage / 'manifest.json').read_text(encoding='utf-8')).get('junction_repair')
                    if report is not None:
                        status['provenance']['junction_repair'] = report
            else:
                status["issues"].append({"message": "No map generation provider is configured"})
            (stage / "job.json").write_text(json.dumps(status, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            os.replace(stage, self.root / job_id)
        return status

    def submit_osm(self, bounds, segment, reverse, verify):
        return self._submit_verified(lambda stage: compile_segment(segment, bounds, stage, reverse=reverse), verify)

    def submit_neighborhood(self, preview, verify):
        def compile_stage(stage):
            compile_neighborhood(preview, stage)
            return json.loads((stage / 'manifest.json').read_text(encoding='utf-8'))
        return self._submit_verified(compile_stage, verify)

    def _submit_verified(self, compile_stage, verify):
        job_id = uuid4().hex
        self.root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.root, prefix='stage-') as temp:
            stage = Path(temp) / 'job'
            stage.mkdir()
            provenance = compile_stage(stage)
            verify(stage)
            status = {'api_version': '1', 'job_id': job_id, 'status': 'compiled', 'issues': [],
                      'provenance': provenance, 'artifacts': {
                          name: f'/api/v1/map-jobs/{job_id}/artifacts/{name}' for name in sorted(ARTIFACTS)}}
            (stage / 'job.json').write_text(json.dumps(status, ensure_ascii=False, allow_nan=False), encoding='utf-8')
            os.replace(stage, self.root / job_id)
        return status

    def get(self, job_id):
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise FileNotFoundError("Unknown map job")
        path = self.root / job_id / "job.json"
        if not path.is_file():
            raise FileNotFoundError("Unknown map job")
        return json.loads(path.read_text(encoding="utf-8"))

    def artifact(self, job_id, filename):
        if filename not in ARTIFACTS or filename not in self.get(job_id)["artifacts"]:
            raise FileNotFoundError("Unknown map artifact")
        return self.root / job_id / filename
