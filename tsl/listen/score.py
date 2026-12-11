"""Turn machine-listening results into AUDIO_V1 scores, calibrated against the benchmark hit reel.

    python -m tsl.listen.score data/scores/audio/listen_flood.json --report reports/listen_flood.md

Rules (all relative to the benchmark, so a judge that rates everything 8 cannot inflate scores):
  emotional_performance (1.5)  1.5 x min(1, E_test / E_bench), E = mean(emotional_range, emotion_fit,
                               overall_delivery), medians over 3 judge runs. Capped at 1.2 if the
                               blind A/B test prefers the benchmark in >= 75% of trials.
  natural_spoken_tamil (1.0)   1.0 x min(1, sounds_human_test / sounds_human_bench). The judge does not
                               know Tamil dialect, so this measures "human, not TTS", not register.
  clarity_pronunciation (1.5)  1.5, minus 0.1 per confusable-letter flag (max 0.6), minus 0.2 if a
                               name in the script is not heard, minus 0.2 if judge clarity is 2+ below
                               the benchmark.
  hook_delivery (2.0)          the measured score, -0.2 if judge hook power is 2+ below the benchmark,
                               +0.1 if it matches or beats it.
If the low anchor (an older, flatter voice take) does not score below the test's own voice track, the judge is not
discriminating: its two criteria are then averaged 50/50 with the previous ear-provisional scores.
"""
import argparse
import json
import statistics as st

from tsl.listen import pron

FIELDS = ["emotional_range", "emotion_fit", "hook_energy_first_5s", "pacing_and_pauses", "clarity",
          "sounds_human_not_tts", "overall_delivery"]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def judge_summary(runs):
    out = {}
    js = [r.get("json") or {} for r in (runs or [])]
    for f in FIELDS:
        vals = [x for x in (_num(j.get(f)) for j in js) if x is not None]
        if vals:
            out[f] = {"median": st.median(vals), "spread": max(vals) - min(vals), "n": len(vals)}
    out["verdicts"] = [j.get("verdict") for j in js if j.get("verdict")]
    out["weak_moments"] = [w for j in js[:1] for w in (j.get("weak_moments") or [])]
    out["tts_artifacts"] = sorted({a for j in js for a in (j.get("tts_artifacts") or []) if a})
    out["valid_runs"] = sum(1 for j in js if j)
    return out


def hook_summary(runs):
    vals = [_num((r.get("json") or {}).get("hook_stop_power")) for r in (runs or [])]
    vals = [v for v in vals if v is not None]
    return {"median": st.median(vals), "spread": max(vals) - min(vals)} if vals else None


def pair_summary(res):
    """Share of blind trials in which the TEST audio was more gripping (both orders)."""
    if not res:
        return None
    wins, n, margins = 0, 0, []
    for order, test_is in (("order_test_first", 1), ("order_other_first", 2)):
        for r in res.get(order) or []:
            j = r.get("json") or {}
            w = _num(j.get("more_gripping"))
            if w is None:
                continue
            n += 1
            won = int(w) == test_is
            wins += won
            m = _num(j.get("margin")) or 0
            margins.append(m if won else -m)
    return {"test_preferred_share": round(wins / n, 2) if n else None, "trials": n,
            "mean_signed_margin": round(sum(margins) / len(margins), 2) if margins else None}


def E(j):
    vals = [j[f]["median"] for f in ("emotional_range", "emotion_fit", "overall_delivery") if f in j]
    return sum(vals) / len(vals) if vals else None


def med(j, f):
    return j[f]["median"] if f in j else None


def score(data):
    items = {it["name"]: it for it in data["items"]}
    J = data["jobs"]
    S = {}
    for name, it in items.items():
        jobs = J.get(name, {})
        s = {"role": it["role"], "part": it.get("part")}
        if jobs.get("judge", {}).get("status") == "done":
            s["judge"] = judge_summary(jobs["judge"]["result"])
        if jobs.get("hook", {}).get("status") == "done":
            s["hook"] = hook_summary(jobs["hook"]["result"])
        for label, j in jobs.items():
            if label.startswith("pair:") and j.get("status") == "done":
                s["pair"] = pair_summary(j["result"])
        asr = jobs.get("asr", {})
        if asr.get("status") == "done":
            r = asr["result"]
            s["asr_text"] = {"ctc": r.get("ctc"), "rnnt": r.get("rnnt")}
            if it.get("script_text"):
                cmp = [pron.compare(it["script_text"], r.get(m) or "", it.get("names", [])) for m in ("ctc", "rnnt")]
                best = max(cmp, key=lambda c: c["word_match_rate"])
                # a confusable-letter flag counts only if both decoders heard it the same way
                both = {(f["script"], f["heard"]) for f in cmp[0]["confusable_letter_flags"]} & \
                       {(f["script"], f["heard"]) for f in cmp[1]["confusable_letter_flags"]}
                best["confusable_flags_both_decoders"] = [{"script": a, "heard": b} for a, b in sorted(both)]
                s["asr"] = best
        errs = {k: v.get("error") for k, v in jobs.items() if v.get("status") == "error"}
        if errs:
            s["errors"] = errs
        S[name] = s

    bench = next((s for s in S.values() if s["role"] == "benchmark" and "judge" in s), None)
    for name, s in S.items():
        it = items[name]
        if s["role"] != "test" or not bench or "judge" not in s:
            continue
        prev = dict(it.get("current_scores", {}))
        new, why = dict(prev), {}
        bj, tj = bench["judge"], s["judge"]
        eb, et = E(bj), E(tj)
        emo = round(1.5 * min(1.0, et / eb), 2) if eb and et else None
        p = s.get("pair") or {}
        if emo is not None and p.get("test_preferred_share") is not None and p["test_preferred_share"] <= 0.25:
            emo = min(emo, 1.2)
        nat = None
        if med(bj, "sounds_human_not_tts") and med(tj, "sounds_human_not_tts"):
            nat = round(min(1.0, med(tj, "sounds_human_not_tts") / med(bj, "sounds_human_not_tts")), 2)
        anchor = next((S[n] for n, i in items.items() if i["role"] == "low_anchor" and i.get("part") == it.get("part")
                       and "judge" in S[n]), None)
        vc = next((S[n] for n, i in items.items() if i["role"] == "voice_check" and i.get("part") == it.get("part")
                   and "judge" in S[n]), None)
        ref_e = E(vc["judge"]) if vc else et  # compare like with like: voice alone vs voice alone
        disc = None
        if anchor:
            disc = E(anchor["judge"]) is not None and ref_e is not None and E(anchor["judge"]) < ref_e
        s["judge_discriminates"] = disc
        if disc is False:
            if emo is not None and "emotional_performance" in prev:
                emo = round((emo + prev["emotional_performance"]) / 2, 2)
            if nat is not None and "natural_spoken_tamil" in prev:
                nat = round((nat + prev["natural_spoken_tamil"]) / 2, 2)
        if emo is not None:
            new["emotional_performance"] = emo
            why["emotional_performance"] = "judge %.1f vs benchmark %.1f; blind A/B: test preferred in %s of %s trials%s" % (
                et, eb, p.get("test_preferred_share"), p.get("trials"),
                "; judge did NOT rank the weak take lower, so blended 50/50 with the ear score" if disc is False else "")
        if nat is not None:
            new["natural_spoken_tamil"] = nat
            why["natural_spoken_tamil"] = "sounds-human %.1f vs benchmark %.1f" % (
                med(tj, "sounds_human_not_tts"), med(bj, "sounds_human_not_tts"))
        a = s.get("asr")
        if a:
            flags = a["confusable_flags_both_decoders"]
            c = 1.5 - min(0.6, 0.1 * len(flags))
            missing_names = [n for n, ok in a["names_heard"].items() if not ok]
            if missing_names:
                c -= 0.2
            if med(tj, "clarity") is not None and med(bj, "clarity") is not None and med(tj, "clarity") <= med(bj, "clarity") - 2:
                c -= 0.2
            new["clarity_pronunciation"] = round(max(0.0, c), 2)
            why["clarity_pronunciation"] = "%d ழ/ள/ற-type flags heard by both decoders; names not heard: %s; ASR word match %.0f%%" % (
                len(flags), ", ".join(missing_names) or "none", 100 * a["word_match_rate"])
        if s.get("hook") and bench.get("hook") and "hook_delivery" in prev:
            h, hb = s["hook"]["median"], bench["hook"]["median"]
            adj = -0.2 if h <= hb - 2 else 0.1 if h >= hb else 0.0
            new["hook_delivery"] = round(min(2.0, prev["hook_delivery"] + adj), 2)
            why["hook_delivery"] = "judge hook power %.1f vs benchmark %.1f (%+.1f)" % (h, hb, adj)
        s["previous"], s["scores"], s["why"] = prev, new, why
        s["total_previous"] = round(sum(prev.values()), 2)
        s["total"] = round(sum(new.values()), 2)
    return S


def report(S, data):
    L = ["# Machine listening results", ""]
    L.append("Pod: %s min, about $%s." % (data.get("minutes"), data.get("approx_cost_usd", "?")))
    L.append("")
    L.append("| File | Role | Emotion (E) | Human-like | Clarity | Hook power | Judge spread | A/B vs benchmark |")
    L.append("|---|---|---|---|---|---|---|---|")
    for n, s in S.items():
        j = s.get("judge", {})
        sp = max([v["spread"] for k, v in j.items() if isinstance(v, dict) and "spread" in v], default=None)
        e = E(j) if j else None
        p = s.get("pair") or {}
        L.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            n, s["role"], "%.1f" % e if e else "-", med(j, "sounds_human_not_tts") or "-", med(j, "clarity") or "-",
            (s.get("hook") or {}).get("median", "-"), sp if sp is not None else "-",
            "%s of %s" % (p.get("test_preferred_share"), p.get("trials")) if p else "-"))
    for n, s in S.items():
        if "scores" not in s:
            continue
        L += ["", "## %s" % n, "", "| Criterion | Before | Now | Why |", "|---|---|---|---|"]
        for k in s["previous"]:
            L.append("| %s | %s | %s | %s |" % (k, s["previous"][k], s["scores"][k], s["why"].get(k, "")))
        L.append("| **Total** | **%.1f** | **%.1f** | |" % (s["total_previous"], s["total"]))
        a = s.get("asr")
        if a:
            L.append("")
            L.append("Pronunciation flags (both decoders): " + (", ".join(
                "%s → %s" % (f["script"], f["heard"]) for f in a["confusable_flags_both_decoders"]) or "none"))
        if s["judge"].get("weak_moments"):
            L.append("Weak moments: " + "; ".join("%s %s" % (w.get("t"), w.get("issue")) for w in s["judge"]["weak_moments"][:6]))
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--report")
    a = ap.parse_args()
    data = json.load(open(a.results, encoding="utf-8"))
    S = score(data)
    json.dump(S, open(a.results.replace(".json", "_scored.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    text = report(S, data)
    if a.report:
        open(a.report, "w", encoding="utf-8").write(text)
    print(text)


if __name__ == "__main__":
    main()
