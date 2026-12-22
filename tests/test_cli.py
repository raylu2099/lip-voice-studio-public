import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
CLI = PROJECT / 'studio.py'

def invoke(*args):
    return subprocess.run(tuple(map(str, args)), capture_output=True, text=True, timeout=30)

class StudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.root.name)
        cls.clip = cls.folder / 'base clip.mp4'
        cls.ref = cls.folder / 'ref.wav'
        cls.text = cls.folder / 'script.txt'
        cls.ref_text = cls.folder / 'ref.txt'
        cls.voice = cls.folder / 'voice.py'
        cls.lip = cls.folder / 'lip.py'
        cls.invalid = cls.folder / 'bad.py'
        cls.text.write_text('现在开始。', encoding='utf-8')
        cls.ref_text.write_text('你好，今天是测试。', encoding='utf-8')
        cls.voice.write_text("""
import json, subprocess, sys
from pathlib import Path
j=json.loads(Path(sys.argv[1]).read_text())
assert j['ref_text'] and Path(j['ref']).is_file()
for x in j['jobs']:
 assert x['text']=='现在开始。' and x['seed']==13
 subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=840:duration=1.40','-y',x['out']],check=True)
""", encoding='utf-8')
        cls.lip.write_text("""
import json, shutil, subprocess, sys
from pathlib import Path
for j in json.loads(Path(sys.argv[1]).read_text()):
 assert j['id']=='shot' and Path(j['audio']).is_file()
 a=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',j['audio']]))
 assert a['streams'][0]['sample_rate']=='16000'
 d=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',j['video']]))
 assert len(d['streams'])==1 and d['streams'][0]['r_frame_rate']=='25/1'
 subprocess.run(['ffmpeg','-v','error','-i',j['video'],'-vf','hue=s=0','-an','-c:v','libx264','-y',j['out']],check=True)
""", encoding='utf-8')
        cls.invalid.write_text("import sys; sys.exit(7)\n", encoding='utf-8')
        for args in [
            ('-f','lavfi','-i','color=blue:s=256x192:r=30:d=2.1','-f','lavfi','-i','sine=frequency=240:duration=2.1','-c:v','libx264','-c:a','aac',cls.clip),
            ('-f','lavfi','-i','sine=frequency=440:duration=3.2',cls.ref),
        ]:
            p=invoke('ffmpeg','-hide_banner','-loglevel','error',*args)
            if p.returncode: raise RuntimeError(p.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.root.cleanup()

    def call(self, output, command='run', *, lip=None, voice=None, extra=()):
        args = [sys.executable, CLI, command, '--output', output]
        if command in ('run','clone'):
            args += ['--voice-backend', voice or self.voice, '--reference', self.ref, '--reference-text',self.ref_text,
                     '--text',self.text,'--seed','13']
        if command in ('run','sync'):
            args += ['--lip-backend', lip or self.lip,'--video', self.clip]
        return invoke(*args,*extra)

    def media(self, path):
        return json.loads(invoke('ffprobe','-v','error','-show_streams','-show_format','-of','json',path).stdout)

    def test_run_validates_and_replaces_source_sound(self):
        output=self.folder/'end-to-end.mp4'
        p=self.call(output)
        self.assertEqual(p.returncode,0,p.stderr)
        m=self.media(output)
        self.assertEqual([s['codec_type'] for s in m['streams']],['video','audio'])
        self.assertEqual(m['streams'][0]['r_frame_rate'],'25/1')
        self.assertEqual(m['streams'][1]['sample_rate'],'48000')
        self.assertAlmostEqual(float(m['streams'][1]['duration']),1.40,delta=0.06)
        raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(output),'-vn','-ar','8000','-ac','1','-f','s16le','-'])
        from array import array
        samples=array('h'); samples.frombytes(raw)
        signs=sum((a>0)!=(b>0) for a,b in zip(samples[1600:8000],samples[1601:8001]))
        self.assertGreater(signs,1000) # 840 Hz clone, not 240 Hz source
        self.assertEqual(json.loads(p.stdout)['mode'],'run')

    def test_clone_produces_nonempty_waveform(self):
        output=self.folder/'clone.wav'
        p=self.call(output,'clone')
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(self.media(output)['streams'][0]['sample_rate'],'48000')

    def test_failed_backend_leaves_no_output(self):
        output=self.folder/'failed.mp4'
        p=self.call(output,lip=self.invalid)
        self.assertNotEqual(p.returncode,0)
        self.assertIn('7',p.stderr)
        self.assertFalse(output.exists())

    def test_existing_output_not_overwritten(self):
        output=self.folder/'already.mp4'
        output.write_bytes(b'keep')
        p=self.call(output)
        self.assertIn('exists',p.stderr)
        self.assertEqual(output.read_bytes(),b'keep')

    def test_short_video_is_not_silently_cut_or_looped(self):
        output=self.folder/'too-short.mp4'
        p=self.call(output,'sync',extra=('--audio',self.ref))
        self.assertNotEqual(p.returncode,0)
        self.assertIn('shorter',p.stderr)
        self.assertFalse(output.exists())
        allowed=self.folder/'loop.mp4'
        p=self.call(allowed,'sync',extra=('--audio',self.ref,'--loop-video'))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertAlmostEqual(float(self.media(allowed)['format']['duration']),3.2,delta=0.10)

    def test_truncated_lip_backend_is_not_mistaken_for_success(self):
        lip = self.folder/'short-worker.py'
        lip.write_text(self.lip.read_text().replace("'hue=s=0'", "'hue=s=0','-t','0.30'"))
        output=self.folder/'truncated.mp4'
        p=self.call(output,lip=lip)
        self.assertIn('truncated',p.stderr)
        self.assertFalse(output.exists())

    def test_timed_out_lip_backend_is_not_mistaken_for_success(self):
        lip=self.folder/'slow.py'
        lip.write_text('from time import sleep; sleep(50)')
        output=self.folder/'timeout.mp4'
        p=self.call(output,lip=lip,extra=('--timeout','1'))
        self.assertIn('timed out',p.stderr)
        self.assertFalse(output.exists())

    def test_remote_input_rejected(self):
        p=invoke(sys.executable, CLI,'sync','--video','https://example.org/test.mp4','--audio',self.ref,
                 '--lip-backend',self.lip,'--output',self.folder/'remote.mp4')
        self.assertNotEqual(p.returncode,0)
        self.assertIn('local file',p.stderr)
