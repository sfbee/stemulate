import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from stemulate.album import detect_album, folder_names, probe_tags, sample_files, suggested_path

class AlbumTests(unittest.TestCase):
    def test_folder_formats_and_safety(self):
        self.assertEqual(folder_names(Path("/Volumes/Music/The Band/First Record"))[:2],("The Band","First Record"))
        self.assertEqual(folder_names(Path("/Volumes/Music/The Band – Album - Deluxe/CD 1"))[:2],("The Band","Album - Deluxe"))
        self.assertEqual(folder_names(Path("/Downloads/First Record"))[:2],("","First Record"))
        self.assertEqual(folder_names(Path("/Users/stephen/First Record"))[:2],("","First Record"))
        self.assertEqual(folder_names(Path("/Music/The Band---First Record"))[:2],("The Band","First Record"))
        self.assertIsNone(suggested_path("/output","..","Album"))
        self.assertEqual(suggested_path("/output","AC/DC","A:B"),Path("/output/AC-DC/A-B"))
        self.assertEqual(suggested_path("/output","../Band","Album/../other"),Path("/output/Band/Album-..-other"))
        self.assertIsNone(suggested_path("","A","B"))
    def test_metadata_precedence_and_compilations(self):
        tags=[{"album_artist":"Various Artists","artist":"Band A","album":"Compilation"},
              {"album_artist":"Various Artists","artist":"Band B","album":"compilation"}]
        result=detect_album(Path("/Music/Incorrect/Guess"),[1,2],probe=lambda n:tags[n-1])
        self.assertEqual((result.artist,result.album),("Various Artists","Compilation"))
        self.assertEqual(result.basis,"WAV metadata")
        result=detect_album(Path("/Music/Artist/Album"),[1,2],probe=lambda n:{"artist":str(n),"album":"Known"})
        self.assertEqual(result.artist,"")
        self.assertEqual(result.album,"Known")
        self.assertTrue(result.warnings)
        self.assertIsNone(detect_album(Path("/Music/A/B"),[1],probe=lambda n:{},cancelled=lambda:True))
    def test_sampling(self):
        values=sample_files(range(200))
        self.assertEqual(len(values),8);self.assertEqual(values[0],0);self.assertEqual(values[-1],199)
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg suite required")
    def test_real_local_wav_tags(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); original=root/"silent.wav"; tagged=root/"tagged.wav"
            with wave.open(str(original),"wb") as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(bytes(16000))
            subprocess.run(["ffmpeg","-v","error","-i",str(original),"-metadata","artist=Test Artist",
                            "-metadata","album=Test Album","-c:a","copy",str(tagged)],check=True)
            tags=probe_tags(tagged)
            self.assertEqual(tags.get("artist"),"Test Artist")
            self.assertEqual(tags.get("album"),"Test Album")
            self.assertEqual(probe_tags(root/"not-found.wav"),{})
