import unittest

import numpy as np

from tsl.listen import pod_server, pron, score, script_text

MD = """## Part 1 of 2: "x"

**Voiceover**

1. {shock} அந்த படகுல மூணு பேருக்கு தான் இடம். /// ஆனா நாங்க நாலு பேர். //
2. {fear} மழை நிக்கவே இல்ல. [SFX: thunder] //

**Visuals:** 1 rain
"""


def judge(v):
    return [{"json": {f: v for f in score.FIELDS}} for _ in range(3)]


class Listen(unittest.TestCase):
    def test_script_parse(self):
        p = script_text.parse(MD)[1]
        self.assertEqual(p["emotions"], ["shock", "fear"])
        self.assertNotIn("/", p["text"])
        self.assertNotIn("thunder", p["text"])

    def test_confusable_flag(self):
        r = pron.compare("மழை நிக்கவே இல்ல", "மளை நிக்கவே இல்ல", names=["செல்வம்"])
        self.assertEqual(r["confusable_letter_flags"][0]["letters"], ["ழ/ள/ல"])
        self.assertFalse(r["names_heard"]["செல்வம்"])
        r = pron.compare("அந்த படகுல", "அந்த படகுல")
        self.assertEqual(r["word_match_rate"], 1.0)

    def test_split_points(self):
        rate = 16000
        x = np.random.randn(rate * 50).astype("float32") * 0.1
        x[rate * 15:rate * 16] = 0  # a pause at 15 s
        cuts = pod_server.split_points(x, rate)
        self.assertTrue(all((b - a) / rate <= 20.1 for a, b in cuts))
        self.assertAlmostEqual(cuts[0][1] / rate, 15, delta=1.0)

    def test_first_json(self):
        self.assertEqual(pod_server._first_json('ok ```json\n{"a": 1,}\n```'), {"a": 1})

    def _data(self, test_e, anchor_e):
        cur = {"hook_delivery": 1.8, "clarity_pronunciation": 1.3, "emotional_performance": 1.2,
               "natural_spoken_tamil": 0.9}
        items = [{"name": "b", "role": "benchmark"},
                 {"name": "t", "role": "test", "part": 1, "script_text": "மழை நிக்கவே இல்ல", "current_scores": cur},
                 {"name": "v", "role": "voice_check", "part": 1},
                 {"name": "a", "role": "low_anchor", "part": 1}]
        asr = {"status": "done", "result": {"ctc": "மளை நிக்கவே இல்ல", "rnnt": "மளை நிக்கவே இல்ல"}}
        pair = {"order_test_first": [{"json": {"more_gripping": 2, "margin": 2}}] * 2,
                "order_other_first": [{"json": {"more_gripping": 1, "margin": 2}}] * 2}
        jobs = {"b": {"judge": {"status": "done", "result": judge(8)},
                      "hook": {"status": "done", "result": [{"json": {"hook_stop_power": 8}}]}},
                "t": {"judge": {"status": "done", "result": judge(test_e)}, "asr": asr,
                      "hook": {"status": "done", "result": [{"json": {"hook_stop_power": 5}}]},
                      "pair:b": {"status": "done", "result": pair}},
                "v": {"judge": {"status": "done", "result": judge(test_e)}},
                "a": {"judge": {"status": "done", "result": judge(anchor_e)}}}
        return {"items": items, "jobs": jobs}

    def test_score_calibrated(self):
        s = score.score(self._data(6, 4))["t"]
        self.assertTrue(s["judge_discriminates"])
        self.assertEqual(s["scores"]["emotional_performance"], 1.12)   # 1.5 * 6/8
        self.assertEqual(s["scores"]["clarity_pronunciation"], 1.2)    # one flag, judge clarity 2 below
        self.assertEqual(s["scores"]["hook_delivery"], 1.6)            # 3 below benchmark
        self.assertEqual(s["pair"]["test_preferred_share"], 0.0)

    def test_score_not_discriminating_blends(self):
        s = score.score(self._data(6, 7))["t"]
        self.assertFalse(s["judge_discriminates"])
        self.assertEqual(s["scores"]["emotional_performance"], round((1.12 + 1.2) / 2, 2))


if __name__ == "__main__":
    unittest.main()
