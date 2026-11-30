"""Typed decisions; no network call occurs until JevProvider.decide is invoked.
Official schema: https://api.typesafe.ai/openapi.json (checked 2026-11-20).
"""
from dataclasses import dataclass
import json
import math
import os
import time
import urllib.request

@dataclass(frozen=True)
class Decision:
    action: str
    source: str
    reason: str
    latency_ms: float
    confidence: float | None
    step: int
    version: int
    model: str | None = None

class JevProvider:
    def __init__(self, model='jev-latest', api_key=None, transport=None, clock=time.monotonic):
        self.model=model
        self._key=api_key if api_key is not None else os.environ.get('TYPESAFE_API_KEY')
        self._transport=transport or self._http
        self._clock=clock

    def _http(self, payload, timeout):
        if not self._key: raise RuntimeError('No API key configured')
        request=urllib.request.Request('https://api.typesafe.ai/v1/systemone',
            data=json.dumps(payload, allow_nan=False).encode(),
            headers={'Authorization':'Bearer '+self._key, 'Content-Type':'application/json'})
        # Do not forward credentials through redirects.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs): return None
        with urllib.request.build_opener(NoRedirect).open(request,timeout=timeout) as response:
            raw=response.read(1024*1024+1)
        if len(raw)>1024*1024: raise ValueError('Oversize decision response')
        return json.loads(raw)

    def decide(self, state, candidates, fallback, deadline_s=.5, min_confidence=.7):
        if not isinstance(candidates,dict) or not 1<=len(candidates)<=255:
            raise ValueError('Provide 1..255 named candidate descriptions')
        if not all(isinstance(k,str) and k and isinstance(v,str) for k,v in candidates.items()):
            raise ValueError('Candidate names/descriptions must be strings')
        if fallback not in candidates: raise ValueError('Fallback must be a candidate')
        if not isinstance(state,dict) or any(type(state.get(k)) is not int or state[k]<0 for k in ('step','version')):
            raise ValueError('State requires nonnegative integer step and version')
        if not math.isfinite(deadline_s) or deadline_s<=0 or not 0<=min_confidence<=1:
            raise ValueError('Invalid decision deadline or confidence threshold')
        state=json.loads(json.dumps(state,allow_nan=False))
        start=self._clock()
        def result(action,source,reason,confidence=None,model=None):
            return Decision(action,source,reason,(self._clock()-start)*1000,confidence,state['step'],state['version'],model)
        payload={'model':self.model,'state':state,'questions':{'action':{
            'type':'choice','instructions':'Select one provided candidate using the observed traffic state. Do not invent actions.',
            'criteria':dict(candidates)}}}
        try:
            response=self._transport(payload,deadline_s)
            if self._clock()-start>deadline_s: return result(fallback,'fallback','deadline_exceeded')
            answer=response['answers']['action']
            choice=answer['choice']; confidence=answer['confidence']; probabilities=answer['probabilities']
            if answer['type']!='choice' or choice not in candidates or set(probabilities)!=set(candidates):
                raise ValueError('Invalid choice schema')
            if type(confidence) not in (int,float) or not math.isfinite(confidence) or not 0<=confidence<=1:
                raise ValueError('Invalid confidence')
            if any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in probabilities.values()):
                raise ValueError('Invalid probabilities')
            if abs(sum(probabilities.values())-1)>.01 or probabilities[choice]<max(probabilities.values()):
                raise ValueError('Inconsistent distribution')
            if confidence<min_confidence: return result(fallback,'fallback','low_confidence',confidence)
            model=response.get('model')
            if not isinstance(model,str) or not model: raise ValueError('Missing model identity')
            return result(choice,'jev','accepted',confidence,model)
        except Exception:
            # Errors never contain API keys, server bodies or input state.
            return result(fallback,'fallback','provider_error')
