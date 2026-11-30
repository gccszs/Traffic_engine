import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
from decision_provider import JevProvider

class ProviderTests(unittest.TestCase):
    def decide(self, response, threshold=.7):
        def transport(payload,timeout):
            self.assertEqual(payload['questions']['action']['type'],'choice')
            self.assertEqual(timeout,.5)
            return response
        return JevProvider(transport=transport).decide({'step':2,'version':0},{'hold':'Keep plan','next':'Request next'},'hold',min_confidence=threshold)
    def response(self):
        return {'model':'fixture-model','answers':{'action':{'type':'choice','choice':'next','confidence':.9,'probabilities':{'hold':.1,'next':.9}}}}
    def test_valid(self):
        d=self.decide(self.response()); self.assertEqual((d.action,d.source,d.step),('next','jev',2))
    def test_low_confidence(self):
        self.assertEqual(self.decide(self.response(),.95).reason,'low_confidence')
    def test_invalid_responses(self):
        for response in ({}, {'answers':{}}, self.response()):
            if 'model' in response: response['answers']['action']['probabilities']['next']=float('nan')
            with self.subTest(response=response): self.assertEqual(self.decide(response).source,'fallback')
    def test_timeout_and_error(self):
        ticks=iter([0,1,1])
        p=JevProvider(transport=lambda *_:self.response(),clock=lambda:next(ticks))
        self.assertEqual(p.decide({'step':0,'version':0},{'hold':'hold','next':'next'},'hold').reason,'deadline_exceeded')
        def bad(*_): raise TimeoutError('secret')
        p=JevProvider(transport=bad)
        self.assertEqual(p.decide({'step':0,'version':0},{'hold':'hold'},'hold').reason,'provider_error')
    def test_bad_inputs(self):
        with self.assertRaises(ValueError): JevProvider().decide({'step':0,'version':0},{'hold':'hold'},'absent')
if __name__=='__main__':unittest.main()
