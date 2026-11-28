#!/usr/bin/env python3
"""Regression tests: a connection/configuration log must never prove AP2 playback."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/ap2'))
from evaluate_stage_c_gate import evaluate,HUMAN_FIELDS,BINARIES
RUN='20261128T090000Z-abc123'


def fixture(base):
    hashes={n:'a'*64 for n in BINARIES}
    report=dict(schema=1,milestone='C',run_id=RUN,machine='iPhone5,2',product_version='6.1.4',
        status='collected',binaries=hashes,audited_binaries=hashes.copy(),checks={n:True for n in
        ['shairport-sync-version','nqptp-root-to-mobile','shairport-ap2-coreaudio-info','shared-memory-cleanup','temporary-jobs-unloaded']})
    obs=dict(run_id=RUN,**{n:True for n in HUMAN_FIELDS})
    samples=[]
    for i in range(16):
        now=(100+i)*10**9
        samples.append(dict(schema=1,run_id=RUN,uid=501,backend='remoteio',now_ns=now,rate=44100,
            running=True,route_valid=True,latency_valid=True,timestamp_valid=True,
            hardware_latency_seconds=.004,render_host_ns=now-1_000_000,
            rendered_frames=i*44100,rendered_timed_frames=i*44100,input_timed_frames=(i+1)*44100,
            master_id=123,clock_sample_ns=now-10_000_000,clock_updates=i+1,
            malformed_callbacks=0,start_errors=0,write_timeouts=0,
            connections=[dict(id=1,auth_ok=1,decrypted_packets=i+1,decoded_frames=(i+1)*44100,classic_decoded_frames=0)]))
    return report,obs,samples


class GateTests(unittest.TestCase):
    def evaluate(self,change=lambda r,o,s:None):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);r,o,s=fixture(base);change(r,o,s)
            (base/'report.json').write_text(json.dumps(r));(base/'observations.json').write_text(json.dumps(o))
            (base/'host-audit.json').write_text(json.dumps(dict(host_audit='passed',errors=[],
                artifacts=[dict(name=n,sha256='a'*64) for n in BINARIES])))
            (base/'audio-status.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in s))
            # The old weak gate accepted these strings in place of executed audio.
            (base/'receiver.stderr.log').write_text('RemoteIO configured. Play connection from sender. decoder_in_use Buffered Audio frames Sync')
            return evaluate(base)
    def test_real_evidence_and_observation(self):self.assertEqual(self.evaluate()['status'],'passed')
    def test_missing_human(self):self.assertEqual(self.evaluate(lambda r,o,s:o.update({HUMAN_FIELDS[1]:None}))['status'],'pending')
    def test_incomplete_collection(self):self.assertEqual(self.evaluate(lambda r,o,s:r.update(status='incomplete'))['status'],'failed')
    def test_false_observation(self):self.assertEqual(self.evaluate(lambda r,o,s:o.update({HUMAN_FIELDS[1]:False}))['status'],'failed')
    def test_mismatched_binary(self):self.assertEqual(self.evaluate(lambda r,o,s:r['binaries'].update(nqptp='b'*64))['status'],'failed')
    def test_cleanup_failed(self):self.assertEqual(self.evaluate(lambda r,o,s:r.update(cleanup_required=['job']))['status'],'failed')
    def test_startup_logs_only(self):self.assertNotEqual(self.evaluate(lambda r,o,s:s.clear())['status'],'passed')
    def test_idle_without_sender_is_pending(self):
        self.assertEqual(self.evaluate(lambda r,o,s:[x.update(connections=[],rate=0,running=False,
                         timestamp_valid=False,rendered_timed_frames=0) for x in s])['status'],'pending')
    def test_silence_only(self):self.assertEqual(self.evaluate(lambda r,o,s:[x.update(rendered_timed_frames=0) for x in s])['status'],'failed')
    def test_short_play(self):self.assertEqual(self.evaluate(lambda r,o,s:s.__delitem__(slice(5,None)))['status'],'failed')
    def test_pair_request_without_success(self):self.assertEqual(self.evaluate(lambda r,o,s:[x['connections'][0].update(auth_ok=0) for x in s])['status'],'failed')
    def test_no_decrypt(self):self.assertEqual(self.evaluate(lambda r,o,s:[x['connections'][0].update(decrypted_packets=0) for x in s])['status'],'failed')
    def test_no_decode(self):self.assertEqual(self.evaluate(lambda r,o,s:[x['connections'][0].update(decoded_frames=0) for x in s])['status'],'failed')
    def test_classic_stream(self):self.assertEqual(self.evaluate(lambda r,o,s:[x['connections'][0].update(classic_decoded_frames=1) for x in s])['status'],'failed')
    def test_stale_ptp(self):self.assertEqual(self.evaluate(lambda r,o,s:[x.update(clock_sample_ns=1) for x in s])['status'],'failed')
    def test_no_ptp_master(self):self.assertEqual(self.evaluate(lambda r,o,s:[x.update(master_id=0) for x in s])['status'],'failed')
    def test_bad_timestamp(self):self.assertEqual(self.evaluate(lambda r,o,s:[x.update(timestamp_valid=False) for x in s])['status'],'failed')
    def test_wrong_run(self):self.assertEqual(self.evaluate(lambda r,o,s:[x.update(run_id='other') for x in s])['status'],'failed')
    def test_root_audio(self):self.assertEqual(self.evaluate(lambda r,o,s:[x.update(uid=0) for x in s])['status'],'failed')
    def test_invalid_report_shape(self):self.assertEqual(self.evaluate(lambda r,o,s:r.clear())['status'],'failed')

if __name__=='__main__':unittest.main()
