"""Tests for theremin.scenario (Phase 2 B): stage lists, the Runner state machine, intervals."""

from __future__ import annotations

import unittest

from theremin import scenario as S


def events_runner(stages):
    ev = []
    r = S.Runner(stages, lambda t, kind, text: ev.append({"t": t, "kind": kind, "text": text}))
    return r, ev


class StagesTest(unittest.TestCase):
    def test_still_scenario_matches_the_plan(self):
        st = S.build("still")
        self.assertEqual([s.name for s in st], ["a0.1", "a0.2", "a0.3", "a1.1", "a1.2", "a1.3",
                                                "a2.1", "a2.2", "a2.3", "aB"])
        self.assertEqual({s.duration_s for s in st if s.kind != "aB"}, {30.0})
        self.assertEqual(st[-1].duration_s, 10.0)
        for s in st:
            s.text.encode("ascii")

    def test_still_without_reference(self):
        st = S.build("still", ("a1", "a2", "aB"))
        self.assertEqual(st[0].name, "a1.1")
        self.assertNotIn("a0", {s.kind for s in st})

    def test_vibrato_rounds(self):
        st = S.build("vibrato")
        self.assertEqual([s.kind for s in st], ["vib", "steady"] * 3)
        self.assertEqual(sum(s.duration_s for s in st), 60.0)

    def test_compare_scenario(self):
        st = S.build("compare", reps=2)
        self.assertEqual([s.name for s in st], ["a1.1", "a1.2", "a2.1", "a2.2", "aB", "b1.vib", "b1.steady"])
        st = S.build("compare", ("a0", "a1"), 1)
        self.assertEqual([s.name for s in st], ["a0.1", "a1.1"])
        self.assertEqual(st[1].pause_s, 15.0)              # time to take the reference away

    def test_loss_scenario(self):
        st = S.build("loss")
        self.assertEqual([s.name for s in st], ["e1", "e2", "e3", "e4", "e5"])
        self.assertEqual([s.duration_s for s in st], [60.0, 30.0, 40.0, 40.0, 30.0])
        cues = {s.name: [c for _, c in S.cue_times(s, 0.0)] for s in st}
        self.assertEqual(cues["e3"], ["CROSS"] * 5)
        self.assertEqual(cues["e4"], ["OUT", "IN"] * 5)
        self.assertAlmostEqual(S.cue_times(st[3], 0.0)[-1][0], 38.0)
        self.assertEqual(cues["e1"], [])
        # Shorter trial stages keep the same number of cues.
        short = S.build("loss", ("e4",), seconds=10.0)[0]
        self.assertEqual(len(S.cue_times(short, 0.0)), 10)
        for s in st:
            s.text.encode("ascii")

    def test_wrap(self):
        lines = S.wrap("one two three four five six", 9)
        self.assertEqual(lines, ["one two", "three", "four five", "six"])
        self.assertTrue(all(len(x) <= 9 for x in lines))


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.stages = [S.Stage("x.1", "x", 10.0, "t", 5.0), S.Stage("x.2", "x", 10.0, "t", 3.0)]

    def test_waits_for_start(self):
        r, ev = events_runner(self.stages)
        self.assertEqual(r.update(100.0).phase, "wait")
        r.start(100.0)
        st = r.update(101.0)
        self.assertEqual((st.phase, st.index), ("pause", 0))
        self.assertAlmostEqual(st.remaining_s, 4.0)
        self.assertEqual(ev, [])

    def test_planned_boundaries_even_after_a_stall(self):
        r, ev = events_runner(self.stages)
        r.start(0.0)
        # The UI stalls from t = 1 to t = 40: every boundary passed is emitted at its planned time.
        st = r.update(40.0)
        self.assertEqual(st.phase, "done")
        self.assertEqual([(e["kind"], e["text"], e["t"]) for e in ev],
                         [("stage_start", "x.1", 5.0), ("stage_end", "x.1", 15.0),
                          ("stage_start", "x.2", 18.0), ("stage_end", "x.2", 28.0)])
        self.assertEqual(S.stage_intervals(ev, self.stages),
                         [("x.1", "x", 5.0, 15.0), ("x.2", "x", 18.0, 28.0)])

    def test_hold_aborts_and_repeats_the_stage(self):
        r, ev = events_runner(self.stages)
        r.start(0.0)
        r.update(7.0)                      # x.1 running since 5
        r.toggle_hold(8.0)
        self.assertEqual(r.update(50.0).phase, "hold")
        r.toggle_hold(50.0)                # resume: pause of x.1 again
        r.update(55.0)
        r.update(80.0)
        self.assertEqual(r.aborted, ["x.1"])
        self.assertEqual(r.completed, ["x.1", "x.2"])
        self.assertEqual(S.stage_intervals(ev, self.stages),
                         [("x.1", "x", 55.0, 65.0), ("x.2", "x", 68.0, 78.0)])

    def test_cues_are_events_at_planned_times(self):
        stage = S.Stage("e4", "e4", 10.0, "t", 5.0, ("OUT", "IN"), 3.0)
        r, ev = events_runner([stage])
        r.start(0.0)
        self.assertEqual(r.update(8.5).cue, "OUT")          # cue at 8, shown for CUE_SHOW_S
        self.assertEqual(r.update(9.6).cue, "")
        r.update(30.0)                                      # a stall: later cues still at their times
        self.assertEqual([(e["t"], e["kind"], e["text"]) for e in ev],
                         [(5.0, "stage_start", "e4"), (8.0, "cue", "e4:OUT"), (11.0, "cue", "e4:IN"),
                          (14.0, "cue", "e4:OUT"), (15.0, "stage_end", "e4")])

    def test_abort_drops_pending_cues(self):
        stage = S.Stage("e3", "e3", 10.0, "t", 5.0, ("CROSS",), 4.0)
        r, ev = events_runner([stage])
        r.start(0.0)
        r.update(6.0)
        r.toggle_hold(6.0)
        r.update(20.0)
        self.assertEqual([e["kind"] for e in ev], ["stage_start", "stage_abort"])

    def test_kind_from_name_without_definitions(self):
        ev = [{"t": 1.0, "kind": "stage_start", "text": "b2.vib"},
              {"t": 2.0, "kind": "stage_end", "text": "b2.vib"},
              {"t": 3.0, "kind": "stage_start", "text": "a1.3"},
              {"t": 4.0, "kind": "stage_end", "text": "a1.3"}]
        self.assertEqual([k for _, k, _, _ in S.stage_intervals(ev)], ["vib", "a1"])

    def test_total(self):
        self.assertEqual(S.total_s(self.stages), 28.0)


if __name__ == "__main__":
    unittest.main()
