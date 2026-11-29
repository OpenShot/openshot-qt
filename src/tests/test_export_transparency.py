"""Exercise shipped transparency presets through the real renderer and codecs."""
from itertools import product
from pathlib import Path
import tempfile
import json
import unittest
from xml.etree import ElementTree

import openshot
from qt_api import QApplication
from classes.export_settings import configure_writer, configure_export_background


ROOT = Path(__file__).resolve().parents[1]


class TransparencyExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_presets_round_trip_animated_background_and_emoji_gaps(self):
        presets = sorted((ROOT / 'presets').glob('alpha_*.xml'))
        self.assertEqual(len(presets), 10)
        for path, exclude_background in product(presets, (False, True)):
            with self.subTest(preset=path.name, exclude_background=exclude_background), tempfile.TemporaryDirectory() as directory:
                preset = ElementTree.parse(str(path)).getroot()
                codec = preset.findtext('videocodec')
                if not openshot.FFmpegWriter.IsValidCodec(codec):
                    continue  # Optional encoders are also hidden by the export dialog.
                sequence = preset.findtext('export-to') == 'Image Sequence'
                mode = ('image_sequence' if sequence else 'video_audio'
                        if preset.findtext('export-to') == 'Video & Audio' else 'video')
                video = dict(vcodec=codec, fps=dict(num=10, den=1), width=96, height=64,
                             pixel_ratio=dict(num=1, den=1), interlace=False, topfirst=False,
                             video_bitrate=1000000, preserve_alpha=True,
                             exclude_background=exclude_background,
                             codec_options={e.get('name'): e.text for e in preset.findall('video-option')})
                audio = dict(acodec=preset.findtext('audiocodec'), sample_rate=48000,
                             channels=2, channel_layout=openshot.LAYOUT_STEREO, audio_bitrate=192000)
                source = openshot.Timeline(96, 64, openshot.Fraction(10, 1), 48000, 2, openshot.LAYOUT_STEREO)
                source.color = openshot.Color(255, 0, 0, 64)
                source.color.red.AddPoint(5, 0, openshot.LINEAR)
                source.color.green.AddPoint(5, 255, openshot.LINEAR)
                source.color.alpha.AddPoint(5, 64, openshot.LINEAR)
                source.color.alpha.AddPoint(9, 0, openshot.LINEAR)
                timeline = openshot.Timeline(96, 64, openshot.Fraction(10, 1), 48000, 2, openshot.LAYOUT_STEREO)
                timeline.SetJson(json.dumps({"color": json.loads(source.color.Json())}))
                clips = []
                for emoji, position in [('1F606', 0), ('1F436', .6)]:
                    clip = openshot.Clip(str(ROOT / 'emojis/color/svg' / (emoji + '.svg')))
                    clip.Start(0); clip.End(.3); clip.Position(position); clip.Layer(1)
                    clip.scale_x = openshot.Keyframe(.5); clip.scale_y = openshot.Keyframe(.5)
                    timeline.AddClip(clip)
                    clips.append(clip)
                original = source.Json()
                configure_export_background(timeline, video)
                self.assertEqual(source.Json(), original)
                timeline.Open()
                container = preset.findtext('videoformat')
                output = str(Path(directory) / ('result.' + ('mkv' if container == 'matroska' else container)))
                writer = None
                if not sequence:
                    writer = openshot.FFmpegWriter(output)
                    configure_writer(writer, video, audio, mode)
                    writer.Open()
                for number in range(1, 10):
                    frame = timeline.GetFrame(number)
                    if sequence:
                        frame.Save(str(Path(directory) / ('%d.png' % number)), 1.0)
                    else:
                        writer.WriteFrame(frame)
                if writer:
                    writer.Close()
                timeline.Close()
                reader = None if sequence else openshot.FFmpegReader(output)
                if reader:
                    reader.Open()

                def pixels(number):
                    if sequence:
                        image = openshot.QtImageReader(str(Path(directory) / ('%d.png' % number)))
                        image.Open()
                        result = image.GetFrame(1).GetPixelsBytes()
                        image.Close()
                        return result
                    return reader.GetFrame(number).GetPixelsBytes()

                decoded = [pixels(number) for number in range(1, 10)]
                first, gap, last = decoded[0], decoded[4], decoded[8]
                # Native storage is premultiplied RGBA. Check RGB as well as alpha
                # to catch accidentally encoding premultiplied colors a second time.
                if video['exclude_background'] or codec == 'gif':
                    self.assertEqual(list(first[:4]), [0, 0, 0, 0])
                    self.assertEqual(list(gap[:4]), [0, 0, 0, 0])
                else:
                    for actual, expected in zip(first[:4], [64, 0, 0, 64]):
                        self.assertLessEqual(abs(actual - expected), 2)
                    for actual, expected in zip(gap[:4], [0, 64, 0, 64]):
                        self.assertLessEqual(abs(actual - expected), 2)
                self.assertEqual(last[3], 0)
                # Emoji pixels survive; transparent gaps don't retain the previous emoji.
                self.assertGreater(max(first[3::4]), 200)
                self.assertLessEqual(max(gap[3::4]), 65 if not video['exclude_background'] and codec != 'gif' else 0)
                if reader:
                    reader.Close()

    def test_standard_mp4_restores_yellow_background_from_project_json(self):
        if not openshot.FFmpegWriter.IsValidCodec('libx264'):
            self.skipTest('libx264 not installed')
        with tempfile.TemporaryDirectory() as directory:
            timeline = openshot.Timeline(96, 64, openshot.Fraction(24, 1), 48000, 2, openshot.LAYOUT_STEREO)
            timeline.SetJson(json.dumps({"color": json.loads(openshot.Color(255, 255, 0, 255).Json())}))
            clips = []
            for emoji, position in [('1F606', 0), ('1F436', 20)]:
                clip = openshot.Clip(str(ROOT / 'emojis/color/svg' / (emoji + '.svg')))
                clip.Start(0); clip.End(1); clip.Position(position); clip.Layer(5)
                clip.scale_x = openshot.Keyframe(.5); clip.scale_y = openshot.Keyframe(.5)
                timeline.AddClip(clip)
                clips.append(clip)
            timeline.Open()
            output = str(Path(directory) / 'yellow.mp4')
            writer = openshot.FFmpegWriter(output)
            writer.SetVideoOptions(True, 'libx264', openshot.Fraction(24, 1), 96, 64,
                                   openshot.Fraction(1, 1), False, False, 1000000)
            writer.Open()
            for number in range(1, 505):
                writer.WriteFrame(timeline.GetFrame(number))
            writer.Close()
            timeline.Close()
            reader = openshot.FFmpegReader(output)
            reader.Open()
            for number in range(1, 505):
                pixels = reader.GetFrame(number).GetPixelsBytes()
                if number in (12, 240, 492):
                    self.assertGreaterEqual(pixels[0], 250)
                    self.assertGreaterEqual(pixels[1], 250)
                    self.assertLessEqual(pixels[2], 5)
                    self.assertEqual(pixels[3], 255)
            reader.Close()

    def test_unsupported_encoder_rejects_alpha_instead_of_silently_discarding_it(self):
        if not openshot.FFmpegWriter.IsValidCodec('libx264'):
            self.skipTest('libx264 not installed')
        with tempfile.TemporaryDirectory() as directory:
            writer = openshot.FFmpegWriter(str(Path(directory) / 'unsupported.mp4'))
            writer.SetVideoOptions(True, 'libx264', openshot.Fraction(10, 1), 32, 24,
                                   openshot.Fraction(1, 1), False, False, 1000000)
            writer.PrepareStreams()
            with self.assertRaisesRegex(Exception, 'cannot preserve transparency'):
                writer.SetOption(openshot.VIDEO_STREAM, 'preserve_alpha', '1')

    def test_gif_clears_opaque_frame_before_transparent_frame(self):
        with tempfile.TemporaryDirectory() as directory:
            output = str(Path(directory) / 'clear.gif')
            writer = openshot.FFmpegWriter(output)
            writer.SetVideoOptions(True, 'gif', openshot.Fraction(10, 1), 32, 24,
                                   openshot.Fraction(1, 1), False, False, 1000000)
            writer.PrepareStreams()
            writer.SetOption(openshot.VIDEO_STREAM, 'preserve_alpha', '1')
            writer.Open()
            for number, color in enumerate(['#ffff0000', '#00000000', '#ff00ff00'], 1):
                writer.WriteFrame(openshot.Frame(number, 32, 24, color))
            writer.Close()
            reader = openshot.FFmpegReader(output)
            reader.Open()
            self.assertEqual(reader.GetFrame(1).GetPixelsBytes()[3], 255)
            self.assertEqual(reader.GetFrame(2).GetPixelsBytes()[3], 0)
            self.assertEqual(reader.GetFrame(3).GetPixelsBytes()[3], 255)
            reader.Close()
