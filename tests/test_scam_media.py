import json
import shutil
import subprocess
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image
from core.utils import scam_media as media


def picture(color):
    out = BytesIO()
    Image.new('RGB', (32, 48), color).save(out, 'JPEG')
    return out.getvalue()


class CollageTests(unittest.TestCase):
    def test_thirty_tiles_remain_one_bounded_image(self):
        frames = [picture('red')] * 29 + [picture('blue')]
        sheet = media.build_collage(frames, [str(i) for i in range(30)], video=True)
        with Image.open(BytesIO(sheet)) as image:
            self.assertEqual(image.size, (2304, 3340))
            self.assertLess(image.width * image.height, 32_000_000)
            first = image.getpixel((192, 28 + 320))
            last = image.getpixel((5 * 384 + 192, 4 * 668 + 28 + 320))
            self.assertGreater(first[0], first[2] + 100)
            self.assertGreater(last[2], last[0] + 100)

    def test_invalid_tile_count_or_labels_are_rejected(self):
        for images, labels in (([], []), ([picture('red')], []), ([picture('red')] * 31, ['x'] * 31)):
            with self.assertRaises(ValueError):
                media.build_collage(images, labels)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg unavailable')
class VideoSamplingTests(unittest.TestCase):
    def make_video(self, seconds, *, with_audio=False):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'fixture.mp4'
            audio = ['-f', 'lavfi', '-i', f'sine=frequency=440:duration={seconds}', '-c:a', 'aac', '-shortest'] if with_audio else []
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi',
                '-i', f'color=red:s=64x96:r=10:d={seconds}', *audio, '-c:v', 'libx264',
                '-threads', '1', '-pix_fmt', 'yuv420p', str(path)],
                check=True, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            return path.read_bytes()

    def test_video_without_sound_returns_no_audio(self):
        self.assertIsNone(media.extract_video_audio(self.make_video(1)))

    def test_video_sound_is_extracted_as_mono_16khz_mp3(self):
        audio = media.extract_video_audio(self.make_video(1, with_audio=True))
        self.assertTrue(audio)
        result = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', 'pipe:0'],
                                input=audio, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=15)
        stream = json.loads(result.stdout)['streams'][0]
        self.assertEqual(stream['codec_name'], 'mp3')
        self.assertEqual(stream['sample_rate'], '16000')
        self.assertEqual(stream['channels'], 1)

    def test_real_video_samples_every_half_second_with_timestamps(self):
        data = self.make_video(2)
        with patch.object(media, 'build_collage', wraps=media.build_collage) as build:
            sheets, count = media.extract_video_collages(data, number=2)
        self.assertEqual(count, 4)
        self.assertEqual(len(sheets), 1)
        self.assertEqual(build.call_args.args[1],
            ['V2 00:00.000', 'V2 00:00.500', 'V2 00:01.000', 'V2 00:01.500'])

    def test_video_splits_into_30_frame_sheets_without_losing_end(self):
        data = self.make_video(52)
        with patch.object(media, 'build_collage', wraps=media.build_collage) as build:
            sheets, count = media.extract_video_collages(data)
        self.assertEqual((len(sheets), count), (4, 104))
        self.assertEqual([len(c.args[0]) for c in build.call_args_list], [30, 30, 30, 14])
        self.assertEqual(build.call_args_list[1].args[1][0], 'V1 00:15.000')
        self.assertEqual(build.call_args.args[1][-1], 'V1 00:51.500')

    def test_sub_half_second_video_still_has_a_frame(self):
        sheets, count = media.extract_video_collages(self.make_video(.1))
        self.assertEqual((len(sheets), count), (1, 1))

    def test_corrupt_video_is_reported(self):
        with self.assertRaisesRegex(ValueError, 'прочитать видео'):
            media.extract_video_collages(b'not a video')

    def test_timeout_removes_temporary_source(self):
        with patch.object(media.subprocess, 'run', side_effect=subprocess.TimeoutExpired('ffprobe', 15)) as run:
            with self.assertRaises(ValueError):
                media.extract_video_collages(b'video')
        source = Path(run.call_args.args[0][-1])
        self.assertFalse(source.parent.exists())

    def test_long_video_is_rejected_without_truncation_or_frame_extraction(self):
        metadata = {'format': {'duration': '301'}, 'streams': [{'codec_type': 'video', 'width': 64, 'height': 96}]}
        with patch.object(media.subprocess, 'run', return_value=type('Result', (), {'stdout': json.dumps(metadata)})()) as run:
            with self.assertRaisesRegex(ValueError, 'обрезания нет'):
                media.extract_video_collages(b'video')
        self.assertEqual(run.call_count, 1)

    def test_video_size_limit_is_checked_before_processing(self):
        with patch.object(media, 'MAX_VIDEO_BYTES', 4), patch.object(media.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                media.extract_video_collages(b'12345')
        run.assert_not_called()
