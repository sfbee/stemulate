import unittest
from stemulate.domain import STEMS
from stemulate.visual_state import SignalFlowState

class SignalStageTests(unittest.TestCase):
    def test_processing_lifecycle(self):
        state=SignalFlowState()
        state.begin(("drums","bass","vocals","other"),("drums","bass"))
        for stage,phase in (("Checking stem cache","prepare"),("Separating instruments on MPS","separate"),
                            ("Retrying separation on CPU","separate"),("Stems ready","ready")):
            state.advance(stage)
            self.assertEqual(state.phase,phase)
        self.assertFalse(state.completed)
        state.advance("Transcribing drums")
        self.assertEqual(state.active,"drums")
        state.advance("Completed drums")
        self.assertIsNone(state.active)
        self.assertEqual(state.completed,{"drums"})
        state.advance("Writing multitrack MIDI and manifest")
        self.assertEqual(state.phase,"export")
        state.advance("Complete")
        self.assertEqual(state.phase,"complete")
        self.assertNotIn("bass",state.completed)
    def test_batch_restart_and_cache_skip(self):
        state=SignalFlowState()
        state.advance("File 1/3: audio · mix.wav · Transcribing guitar")
        self.assertEqual(state.active,"guitar")
        state.advance("File 1/3: audio · mix.wav · Completed guitar")
        self.assertEqual(state.completed,{"guitar"})
        state.advance("File 1/3: audio · mix.wav · finished")
        self.assertEqual(state.phase,"between")
        state.begin(STEMS,("bass",),True)
        self.assertFalse(state.completed)
        self.assertIsNone(state.active)
        self.assertTrue(state.supplied)
        state.advance("Stems ready")
        self.assertEqual(state.phase,"ready")
