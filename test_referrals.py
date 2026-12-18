import unittest
from pathlib import Path
class ReferralTest(unittest.TestCase):
    def test_only_fixed_public_placement_codes(self):
        root=Path(__file__).parent
        panel=(root/'panel.html').read_text()
        for name in ['toolbar','intro','about']:
            self.assertIn('href="https://pherrite.com/fitfix/?ref=orca-'+name+'"',panel)
        self.assertIn('https://pherrite.com/fitfix/?ref=orca-copy',(root/'workflow.js').read_text())
        self.assertIn('https://pherrite.com/fitfix/?ref=orca-listing',(root/'docs/ORCA-HUB-LISTING.md').read_text())
