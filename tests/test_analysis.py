import importlib.util
import pathlib
import tempfile
import unittest
import zipfile

MODULE=pathlib.Path(__file__).resolve().parents[1]/'tools/analyze_reports.py'
spec=importlib.util.spec_from_file_location('analysis',MODULE)
analysis=importlib.util.module_from_spec(spec); spec.loader.exec_module(analysis)


def report(records, trial=None):
    return {'records':records,'metadata':{},'trial':trial or {},'system':[],'label':'fixture'}

class AnalysisTests(unittest.TestCase):
    def test_silent_teardown_not_labeled_exact_cause(self):
        r=report([{'utc':'2026-12-17T06:01:18Z','beacon_state':'1'},
                  {'utc':'2026-12-17T06:01:18Z','receive_counter_age_at_state_change':'0'}])
        result=analysis.summarize(r)
        self.assertEqual(result['exact_cause'],'UNDETERMINED')
        self.assertIn('No exact network failure code',result['findings'][0])
        self.assertIn('four-player comparison is incomplete',analysis.compare([r]))

    def test_failure_category_is_evidence_not_underlying_cause(self):
        r=report([{'utc':'2026-12-17T06:01:18Z','event':'network_error','type':'ConnectionTimeout'}])
        text=analysis.compare([r])
        self.assertIn('ConnectionTimeout',text)
        self.assertIn('not its underlying cause',text)

    def test_configuration_mismatch_and_duplicate_players_warn(self):
        r=report([],{'player':'P1','run':'round1','condition':'baseline'})
        r['metadata']['syncExperimentConfigured']=True
        self.assertIn('INVALID TRIAL',analysis.compare([r]))
        self.assertIn('Duplicate player labels',analysis.compare([r,r]))

    def test_zip_loaded_without_extracting_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            archive=pathlib.Path(folder)/'report.zip'
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('../../JJKNetLab-events.log','[JJKNetLab] 2026-12-17T06:01:18Z beacon_state=1')
            result=analysis.load_report(archive)
            self.assertEqual(result['records'][0]['beacon_state'],'1')
            self.assertEqual(len(list(pathlib.Path(folder).iterdir())),1)

    def test_inactivity_and_frame_stall_are_distinguished(self):
        r=report([{'utc':'2026-12-17T06:01:18Z','diag':'input','frame_age_s':'8','calls':'5'},
                  {'utc':'2026-12-17T06:01:18Z','diag':'receive_stall','age_s':'45'}])
        text=analysis.compare([r])
        self.assertIn('without advancing',text)
        self.assertIn('not proof of packet loss',text)

if __name__=='__main__': unittest.main(verbosity=2)
