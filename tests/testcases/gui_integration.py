#!/usr/bin/python3
#
# SoundConverter - GNOME application for converting between audio formats.
# Copyright 2004 Lars Wirzenius
# Copyright 2005-2025 Gautier Portet
# Copyright 2020-2025 Sezanzeb
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; version 3 of the License.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA 02111-1307
# USA

"""Tests that start soundconverter and try to convert files."""

import os
import shutil
import time
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import patch

from gi.repository import Gdk, GLib, GObject, Gst, Gtk
from util import launch, reset_settings

from soundconverter.gstreamer.converter import Converter, available_elements
from soundconverter.interface.mainloop import gtk_iteration
from soundconverter.interface.preferences import encoders
from soundconverter.interface.ui import ErrorDialog, win
from soundconverter.util.fileoperations import filename_to_uri
from soundconverter.util.formats import get_quality
from soundconverter.util.namegenerator import basename_patterns
from soundconverter.util.settings import get_gio_settings, settings

original_available_elements = available_elements.copy()


cwd = os.getcwd()


class GUIIntegration(unittest.TestCase):
    def setUp(self):
        # reset quality settings, since they may be invalid for the ui mode
        # (e.g. an aribtrary mp3 quality of 200 does not exist for the ui)
        gio_settings = get_gio_settings()
        gio_settings.set_int("mp3-abr-quality", get_quality("audio/mpeg", -1, "abr"))
        gio_settings.set_int("mp3-vbr-quality", get_quality("audio/mpeg", -1, "vbr"))
        gio_settings.set_int("mp3-cbr-quality", get_quality("audio/mpeg", -1, "cbr"))
        gio_settings.set_int("opus-bitrate", get_quality("audio/ogg; codecs=opus", -1))
        gio_settings.set_int("aac-quality", get_quality("audio/x-m4a", -1))
        gio_settings.set_double("vorbis-quality", get_quality("audio/x-vorbis", -1))
        gio_settings.set_boolean("delete-original", False)

        # conversion setup
        selected_folder = filename_to_uri("tests/tmp")
        gio_settings.set_string("selected-folder", selected_folder)
        gio_settings.set_boolean("create-subfolders", False)
        gio_settings.set_boolean("same-folder-as-input", False)
        gio_settings.set_int("name-pattern-index", 0)
        gio_settings.set_boolean("replace-messy-chars", True)
        gio_settings.set_boolean("delete-original", False)

        if os.path.isdir("tests/tmp/"):
            shutil.rmtree("tests/tmp")
        os.makedirs("tests/tmp", exist_ok=True)

    def tearDown(self):
        win[0].close()
        reset_settings()
        if os.path.isdir("tests/tmp/"):
            shutil.rmtree("tests/tmp")
        available_elements.update(original_available_elements)

    def _create_longer_file(self):
        """Create a file that is still being converted when the test looks at it.

        The conversion should be faster than the pauses in the tests though.
        """
        path = "tests/tmp/input/a.wav"
        os.makedirs(os.path.dirname(path))
        with wave.open(path, "wb") as file:
            file.setparams((1, 2, 48000, 0, "NONE", None))
            # noise, because silence is encoded much faster
            file.writeframes(os.urandom(2 * 48000 * 20))
        return path

    def _wait_for_conversion_to_finish(self, window):
        queue = window.converter_queue
        while not queue.finished:
            # as Gtk.main is replaced by gtk_iteration, the unittests
            # are responsible about when soundconverter continues
            # to work on the conversions and updating the GUI
            gtk_iteration()

    def test_conversion_simple(self):
        gio_settings = get_gio_settings()
        gio_settings.set_int("opus-bitrate", get_quality("audio/ogg; codecs=opus", 3))

        launch(["tests/test data/audio/a.wav"])
        self.assertEqual(settings["main"], "gui")
        window = win[0]

        # setup for conversion
        window.prefs.change_mime_type("audio/ogg; codecs=opus")
        # start conversion
        window.on_convert_button_clicked()

        # wait for the assertions until all files are converted
        self._wait_for_conversion_to_finish(window)

        self.assertTrue(os.path.isdir("tests/tmp/"))
        self.assertTrue(os.path.isfile("tests/tmp/a.opus"))

    def test_conversion(self):
        gio_settings = get_gio_settings()
        gio_settings.set_int("opus-bitrate", get_quality("audio/ogg; codecs=opus", 3))

        launch(
            [
                "tests/test data/audio/a.wav",
                "tests/test data/audio/strângë chàrs фズ.wav",
                "tests/test data/audio/",
                "tests/test data/empty",
            ]
        )
        self.assertEqual(settings["main"], "gui")
        window = win[0]

        # check if directory is read correctly
        expected_filelist = [
            "tests/test data/audio/a.wav",
            "tests/test data/audio/strângë chàrs фズ.wav",
            "tests/test data/audio/b/c.mp3",
        ]
        uris = [filename_to_uri(path) for path in expected_filelist]
        self.assertCountEqual(uris, win[0].filelist.filelist)
        for uri in uris:
            self.assertIn(uri, win[0].filelist.filelist)

        window.prefs.change_mime_type("audio/ogg; codecs=opus")

        # A short conversion may already be finished when on_convert_button_clicked
        # returns, so look at the pipelines at the moment they are started.
        started = {}
        original_convert = Converter._convert

        def convert(task):
            original_convert(task)
            bus = task.pipeline.get_bus()
            connected = GObject.signal_handler_is_connected(bus, task.watch_id)
            started[task] = (task.pipeline, bus, connected)

        patcher = patch.object(Converter, "_convert", convert)
        patcher.start()
        self.addCleanup(patcher.stop)

        window.on_convert_button_clicked()

        queue = window.converter_queue

        # wait for the assertions until all files are converted
        self._wait_for_conversion_to_finish(window)

        first_conversion = queue.all_tasks[0]
        pipeline, first_bus, was_connected = started[first_conversion]
        # was listening for messages
        self.assertTrue(was_connected)

        self.assertEqual(len(queue.all_tasks), 3)
        self.assertTrue(queue.all_tasks[0].done)
        self.assertTrue(queue.all_tasks[1].done)
        self.assertTrue(queue.all_tasks[2].done)
        self.assertEqual(queue.all_tasks[0].get_progress()[0], 1)
        self.assertEqual(queue.all_tasks[1].get_progress()[0], 1)
        self.assertEqual(queue.all_tasks[2].get_progress()[0], 1)

        # (total_progress, [(sound_file, progress), ...])
        self.assertEqual(queue.get_progress()[0], 1)
        self.assertEqual(queue.get_progress()[1][0][1], 1)
        self.assertEqual(queue.get_progress()[1][1][1], 1)
        self.assertEqual(queue.get_progress()[1][2][1], 1)
        self.assertIs(queue.get_progress()[1][0][0], queue.all_tasks[0])
        self.assertIs(queue.get_progress()[1][1][0], queue.all_tasks[1])
        self.assertIs(queue.get_progress()[1][2][0], queue.all_tasks[2])

        self.assertIsNotNone(queue.all_tasks[0].sound_file.duration)
        self.assertIsNotNone(queue.all_tasks[1].sound_file.duration)
        self.assertIsNotNone(queue.all_tasks[2].sound_file.duration)

        duration = queue.get_duration()
        time.sleep(0.05)
        # The duration may not increase by 0.05 seconds, because it's finished
        self.assertLess(abs(queue.get_duration() - duration), 0.001)

        self.assertEqual(len(queue.done), len(expected_filelist))

        # 'tests/test data/empty' causes the commonprefix to be everything
        # up to 'audio', hence an 'audio' folder is created
        self.assertTrue(os.path.isdir("tests/tmp/audio/"))
        self.assertTrue(os.path.isfile("tests/tmp/audio/a.opus"))
        self.assertTrue(os.path.isfile("tests/tmp/audio/strange_chars_.opus"))
        self.assertTrue(os.path.isfile("tests/tmp/audio/b/c.opus"))
        # no duplicates in the GUI:
        self.assertFalse(os.path.isfile("tests/tmp/a.opus"))

        errors = sum([1 for task in queue.done if task.error])
        self.assertEqual(errors, 0)
        self.assertNotIn("error", window.statustext.get_text())
        self.assertFalse(window.filelist.progress_column.get_visible())

        self.assertEqual(len(window.filelist.invalid_files_list), 2)
        self.assertIn("empty/a", window.filelist.invalid_files_list)
        self.assertIn("empty/b/c", window.filelist.invalid_files_list)

        # cleans up at the end. Important because otherwise it will crash
        # because too many files are open.
        self.assertEqual(pipeline.get_state(0).state, Gst.State.NULL)
        self.assertIsNone(queue.all_tasks[0].pipeline)

        # correctly stops listening for messages to avoid a leakage of
        # open fds https://bugs.launchpad.net/soundconverter/+bug/1928210
        self.assertFalse(
            GObject.signal_handler_is_connected(first_bus, first_conversion.watch_id)
        )

    def test_pause_resume(self):
        gio_settings = get_gio_settings()
        gio_settings.set_int("opus-bitrate", get_quality("audio/ogg; codecs=opus", 3))

        path = self._create_longer_file()
        launch([path])
        self.assertEqual(settings["main"], "gui")
        self.assertEqual(settings["debug"], False)

        window = win[0]

        expected_filelist = [path]
        self.assertCountEqual(
            [filename_to_uri(path) for path in expected_filelist],
            win[0].filelist.filelist,
        )

        window.prefs.change_mime_type("audio/ogg; codecs=opus")

        window.on_convert_button_clicked()

        queue = window.converter_queue
        self.assertEqual(len(queue.running), 1)
        self.assertEqual(len(queue.done), 0)
        self.assertEqual(queue.pending.qsize(), 0)
        Gtk.main_iteration()

        window.on_button_pause_clicked()  # pause

        duration = queue.get_duration()
        # my computer needs ~0.03 seconds to convert it. So sleep some
        # significantly longer time than that to make sure pause actually
        # pauses the conversion.
        time.sleep(0.5)
        gtk_iteration()
        self.assertTrue(window.filelist.progress_column.get_visible())
        self.assertEqual(len(queue.running), 1)
        self.assertEqual(len(queue.done), 0)
        self.assertEqual(queue.pending.qsize(), 0)
        self.assertLess(abs(queue.get_duration() - duration), 0.001)
        self.assertFalse(os.path.isfile("tests/tmp/a.opus"))

        window.on_button_pause_clicked()  # resume

        start = time.time()
        self._wait_for_conversion_to_finish(window)

        if time.time() - start > 0.4:
            print(
                "The test may not work as intended because the conversion"
                "may take longer than the pause duration."
            )

        self.assertEqual(len(queue.running), 0)
        self.assertEqual(len(queue.done), 1)
        self.assertEqual(queue.pending.qsize(), 0)
        self.assertGreater(queue.get_duration(), duration)
        self.assertEqual(queue.get_progress()[0], 1)

        converter_queue = window.converter_queue
        self.assertEqual(len(converter_queue.done), len(expected_filelist))

        self.assertTrue(os.path.isfile("tests/tmp/a.opus"))

        errors = sum([1 for task in converter_queue.done if task.error])
        self.assertEqual(errors, 0)
        self.assertNotIn("error", window.statustext.get_text())
        self.assertFalse(window.filelist.progress_column.get_visible())
        self.assertEqual(len(window.filelist.invalid_files_list), 0)

    def test_cancel(self):
        gio_settings = get_gio_settings()
        gio_settings.set_int("opus-bitrate", get_quality("audio/ogg; codecs=opus", 3))

        launch([self._create_longer_file()])
        self.assertEqual(settings["main"], "gui")
        self.assertEqual(settings["debug"], False)

        window = win[0]

        window.prefs.change_mime_type("audio/ogg; codecs=opus")

        window.on_convert_button_clicked()
        gtk_iteration(True)
        queue = window.converter_queue
        pipeline = queue.all_tasks[0].pipeline

        # quick check if the conversion correctly started
        self.assertEqual(len(queue.running), 1)
        pipeline_state = pipeline.get_state(Gst.CLOCK_TIME_NONE).state
        self.assertEqual(pipeline_state, Gst.State.PLAYING)

        window.on_button_cancel_clicked()

        # the task should not be running anymore
        self.assertEqual(len(queue.running), 0)
        # the running task is put back into pending
        self.assertEqual(queue.pending.qsize(), 1)
        pipeline_state = pipeline.get_state(Gst.CLOCK_TIME_NONE).state
        self.assertEqual(pipeline_state, Gst.State.NULL)

        # my computer needs ~0.03 seconds to convert it. So sleep some
        # significantly longer time than that to make sure cancel actually
        # cancels the conversion.
        time.sleep(0.5)
        gtk_iteration()
        self.assertFalse(window.filelist.progress_column.get_visible())
        self.assertEqual(len(queue.running), 0)
        self.assertEqual(len(queue.done), 0)
        self.assertEqual(queue.pending.qsize(), 1)
        self.assertFalse(os.path.isfile("tests/tmp/a.opus"))
        pipeline_state = pipeline.get_state(Gst.CLOCK_TIME_NONE).state
        self.assertEqual(pipeline_state, Gst.State.NULL)

        window.on_convert_button_clicked()
        gtk_iteration(True)
        new_queue = window.converter_queue
        new_pipeline = new_queue.all_tasks[0].pipeline

        # the new queue is running now instead
        self.assertEqual(len(new_queue.running), 1)
        new_pipeline_state = new_pipeline.get_state(Gst.CLOCK_TIME_NONE).state
        self.assertEqual(new_pipeline_state, Gst.State.PLAYING)
        # the old one is not running
        old_pipeline_state = pipeline.get_state(Gst.CLOCK_TIME_NONE).state
        self.assertEqual(old_pipeline_state, Gst.State.NULL)
        self.assertEqual(len(queue.running), 0)
        self.assertEqual(queue.pending.qsize(), 1)

        gtk_iteration()
        self.assertTrue(window.filelist.progress_column.get_visible())

        start = time.time()
        while not new_queue.finished:
            gtk_iteration()
        if time.time() - start > 0.4:
            print(
                "The test may not work as intended because the conversion"
                "may take longer than the cancel duration."
            )

        # the old queue object didn't finish anything
        self.assertEqual(len(queue.done), 0)
        self.assertEqual(queue.pending.qsize(), 1)

        # the new queue finished
        self.assertEqual(len(new_queue.running), 0)
        self.assertEqual(len(new_queue.done), 1)
        self.assertEqual(new_queue.pending.qsize(), 0)
        self.assertEqual(new_queue.get_progress()[0], 1)
        self.assertEqual(new_pipeline.get_state(0).state, Gst.State.NULL)

        self.assertTrue(os.path.isfile("tests/tmp/a.opus"))

    def test_conversion_pattern(self):
        gio_settings = get_gio_settings()
        gio_settings.set_int("aac-quality", get_quality("audio/x-m4a", 3))

        gio_settings.set_int("name-pattern-index", -1)
        filename_pattern = "{Title}/f o"
        gio_settings.set_string("custom-filename-pattern", filename_pattern)

        gio_settings.set_boolean("create-subfolders", True)
        gio_settings.set_int("subfolder-pattern-index", 0)

        gio_settings.set_boolean("replace-messy-chars", False)

        launch(
            [
                "tests/test data/audio/a.wav",
                "tests/test data/audio/strângë chàrs фズ.wav",
                "tests/test data/audio/",
                "tests/test data/empty",
                "--debug",
            ]
        )
        self.assertEqual(settings["debug"], True)

        window = win[0]

        # setup for conversion. mp4mux was not sending tag messages, so
        # make sure that tags from the discovery are properly used in the
        # conversion
        window.prefs.change_mime_type("audio/x-m4a")

        window.on_convert_button_clicked()

        self._wait_for_conversion_to_finish(window)

        # input files should not have been deleted
        self.assertTrue(os.path.isfile("tests/test data/audio/a.wav"))
        self.assertTrue(os.path.isfile("tests/test data/audio/strângë chàrs фズ.wav"))

        self.assertTrue(os.path.isdir("tests/tmp/"))
        self.assertTrue(
            os.path.isfile("tests/tmp/Unknown Artist/Unknown Album/a/f o.m4a")
        )
        self.assertTrue(
            os.path.isfile(
                "tests/tmp/Unknown Artist/Unknown Album/strângë chàrs фズ/f o.m4a"
            )
        )
        self.assertTrue(os.path.isfile("tests/tmp/test_artist/test_album/c/f o.m4a"))

    def test_non_overwriting(self):
        gio_settings = get_gio_settings()
        gio_settings.set_int("opus-bitrate", get_quality("audio/ogg; codecs=opus", 3))

        launch(["tests/test data/audio/a.wav"])
        self.assertEqual(settings["main"], "gui")
        window = win[0]

        window.prefs.change_mime_type("audio/ogg; codecs=opus")

        # create a few duplicates
        for _ in range(3):
            window.on_convert_button_clicked()
            self._wait_for_conversion_to_finish(window)

        self.assertTrue(os.path.isfile("tests/tmp/a.opus"))
        self.assertTrue(os.path.isfile("tests/tmp/a_(1).opus"))
        self.assertTrue(os.path.isfile("tests/tmp/a_(2).opus"))

    def test_delete_original(self):
        gio_settings = get_gio_settings()
        gio_settings.set_int("opus-bitrate", get_quality("audio/ogg; codecs=opus", 3))
        gio_settings.set_boolean("delete-original", True)

        os.system('cp "tests/test data/audio/a.wav" "tests/tmp/a.wav"')
        self.assertTrue(os.path.isfile("tests/tmp/a.wav"))

        launch(["tests/tmp/a.wav"])
        self.assertEqual(settings["main"], "gui")
        window = win[0]

        window.prefs.change_mime_type("audio/ogg; codecs=opus")

        window.on_convert_button_clicked()
        self._wait_for_conversion_to_finish(window)

        self.assertTrue(os.path.isfile("tests/tmp/a.opus"))

        # should have been deleted
        self.assertFalse(os.path.isfile("tests/tmp/a.wav"))

    def test_missing_plugin(self):
        gio_settings = get_gio_settings()

        # delete the second element in the list of available encoders,
        # in order to test how the higher indexes behave. Selecting any
        # format row on the ui should still properly match to the right
        # encoder.
        mime_to_delete, encoder_to_delete, display_name_to_delete = encoders[1]
        selected_index = 2
        mime_to_select = encoders[selected_index][0]
        # Test doesn't support multiple options like in m4a (faac,avenc_aac)
        # currently. If needed rewrite this.
        self.assertNotIn(",", encoder_to_delete)
        # This should trigger deleting the mp3 element from the dropdown
        # in set_widget_initial_values:
        available_elements.remove(encoder_to_delete)

        launch()
        window = win[0]

        self.assertNotIn(mime_to_delete, window.prefs.present_mime_types)

        for row in window.prefs.liststore8:
            if display_name_to_delete == row[0]:
                raise AssertionError(
                    f'Expected "{display_name_to_delete}" to be missing'
                )

        window.prefs.output_mime_type.set_active_id(encoders[selected_index][2])

        # indexes should all map to each other properly without having to
        # modify `encoders`.
        self.assertEqual(gio_settings.get_string("output-mime-type"), mime_to_select)

    def test_non_audio(self):
        # launch a window, insert a folder containing empty files, check
        # list of non-audio files, check conversion output
        launch()
        window = win[0]
        window.filelist.add_uris(["file:///" + os.path.realpath("tests/test%20data")])

        while window.filelist.discoverers is None:
            gtk_iteration()

        discoverer_queue = window.filelist.discoverers
        while not discoverer_queue.finished:
            gtk_iteration()

        self.assertIn("test data/empty/b/c", window.filelist.invalid_files_list)
        self.assertIn("test data/empty/a", window.filelist.invalid_files_list)
        self.assertIn("test data/a.iso", window.filelist.invalid_files_list)

        # due to the dialog being opened with .run, it would be blocking in
        # a new main loop until the close button is clicked by hand (see
        # https://lazka.github.io/pgi-docs/#Gtk-3.0/classes/Dialog.html)
        # so add closing the dialog to pending events.
        # Using .show instead of .run would probably work fine as well.
        GLib.idle_add(lambda: window.showinvalid_dialog_closebutton.clicked())
        window.on_showinvalid_activate()

        text = window.showinvalid_dialog_list.get_buffer().props.text
        self.assertIn("test data/empty/b/c", text)
        self.assertIn("test data/empty/a", text)
        self.assertIn("test data/a.iso", text)

        window.prefs.change_mime_type("audio/mpeg")

        window.on_convert_button_clicked()
        self._wait_for_conversion_to_finish(window)

        # it uses the commonprefix of all files, not just the valid ones
        self.assertTrue(os.path.isfile("tests/tmp/test_data/audio/b/c.mp3"))
        self.assertTrue(os.path.isfile("tests/tmp/test_data/audio/a.mp3"))
        self.assertTrue(os.path.isfile("tests/tmp/test_data/audio/strange_chars_.mp3"))
        self.assertFalse(os.path.isfile("tests/tmp/test_data/empty/b/c"))
        self.assertFalse(os.path.isfile("tests/tmp/test_data/empty/a"))
        self.assertFalse(os.path.isfile("tests/tmp/test_data/a.iso"))

    # prevent tests stalling on error
    @patch("soundconverter.interface.ui.ErrorDialog.show_error")
    def test_all_m4a_encoders(self, mock_handler):
        # don't test unavalable encoders
        encoders = [
            encoder
            for encoder in ["fdkaacenc", "faac", "avenc_aac"]
            if encoder in original_available_elements
        ]

        for encoder in encoders:
            # create one large and one small file to test if the quality
            # setting is respected
            for quality_index in [0, 5]:
                launch(["tests/test data/audio/a.wav"])
                window = win[0]
                window.prefs.change_mime_type("audio/x-m4a")

                class FakeComboBox:
                    """Act like some quality is selected."""

                    def get_active(self):
                        return quality_index

                window.prefs.on_aac_quality_changed(FakeComboBox())

                get_gio_settings().set_string(
                    "selected-folder",
                    "file://"
                    + os.path.realpath(f"tests/tmp/{encoder}/{quality_index}"),
                )

                available_elements.clear()
                available_elements.update({encoder, "mp4mux"})
                window.on_convert_button_clicked()
                self._wait_for_conversion_to_finish(window)
                win[0].close()

            path_5 = f"tests/tmp/{encoder}/5/a.m4a"
            path_0 = f"tests/tmp/{encoder}/0/a.m4a"
            self.assertTrue(path_5)
            self.assertTrue(path_0)
            size_5 = os.path.getsize(path_5)
            size_0 = os.path.getsize(path_0)
            self.assertLess(size_0, size_5)

    @patch("soundconverter.interface.ui.ErrorDialog.show_error")
    def test_single_error_dialog(self, show_error):
        with open("tests/tmp/file", "w"):
            pass
        launch(["tests/test data/audio/"])
        window = win[0]
        window.prefs.change_mime_type("audio/x-flac")
        # a folder can't be created inside of a file
        folder = filename_to_uri("tests/tmp/file/out")
        get_gio_settings().set_string("selected-folder", folder)
        window.on_convert_button_clicked()
        self._wait_for_conversion_to_finish(window)

        show_error.assert_called_once()
        self.assertIn("3", show_error.call_args[0][0])
        self.assertIn("a.wav", show_error.call_args[0][1])

    def test_error_dialog_escapes_markup(self):
        launch()
        dialog = ErrorDialog(win[0].builder)
        with patch.object(dialog, "dialog"):
            dialog.show_error("a < b", "/Rock & Roll/a.wav")
        self.assertEqual(dialog.primary.get_text(), "a < b")
        self.assertEqual(dialog.secondary.get_text(), "/Rock & Roll/a.wav")

    def test_rows_after_remove(self):
        launch(
            [
                "tests/test data/audio/strângë chàrs фズ.wav",
                "tests/test data/audio/b/c.mp3",
                "tests/test data/audio/a.wav",
            ]
        )
        window = win[0]
        window.filelist_selection.select_path(0)
        window.on_remove_activate()
        self.assertEqual(len(window.filelist.model), 2)
        for sound_file in window.filelist.get_files():
            row = window.filelist.model[sound_file.filelist_row]
            self.assertIs(row[1], sound_file)

    def test_shortcuts(self):
        # https://bugs.launchpad.net/soundconverter/+bug/2040248
        launch(["tests/test data/audio/a.wav", "tests/test data/audio/b/c.mp3"])
        window = win[0]
        filelist = window.filelist

        def press(key, modifiers=0):
            return Gtk.accel_groups_activate(window.widget, key, modifiers)

        # nothing is selected
        window.filelist_selection.unselect_all()
        press(Gdk.KEY_Delete)
        self.assertEqual(len(filelist.model), 2)

        window.filelist_selection.select_path(0)
        # not while converting
        with patch.object(window, "is_running", return_value=True):
            window.set_sensitive()
            press(Gdk.KEY_Delete)
            self.assertEqual(len(filelist.model), 2)

        window.set_sensitive()
        self.assertTrue(press(Gdk.KEY_Delete))
        self.assertEqual(len(filelist.model), 1)

        for key, chooser in (
            (Gdk.KEY_o, window.addchooser),
            (Gdk.KEY_f, window.addfolderchooser),
        ):
            with patch.object(chooser, "run", return_value=Gtk.ResponseType.CANCEL):
                self.assertTrue(press(key, Gdk.ModifierType.CONTROL_MASK))
                chooser.run.assert_called_once()

    def test_file_filter_with_multiple_extensions(self):
        launch()
        for name, expected in (("a.ogg", True), ("a.OGA", True), ("a.mp3", False)):
            info = SimpleNamespace(display_name=name)
            result = win[0].addfile_filter_cb(info, "*.ogg;*.oga")
            self.assertEqual(result, expected, name)

    def test_ignores_example_name_errors(self):
        # https://bugs.launchpad.net/soundconverter/+bug/1934517
        def fail(*args):
            # make the constructor raise an error
            raise ValueError()

        init = "soundconverter.util.namegenerator.TargetNameGenerator.__init__"
        with patch(init, fail):
            # won't crash because an error in update_example is not critical
            # enough
            launch()
            window = win[0]
            window.prefs.update_example()

    def test_no_resampling_for_opus(self):
        # https://bugs.launchpad.net/soundconverter/+bug/2002018
        gio_settings = get_gio_settings()
        gio_settings.set_boolean("output-resample", True)
        gio_settings.set_int("resample-rate", 8000)
        self.addCleanup(gio_settings.set_boolean, "output-resample", False)
        launch(["tests/test data/audio/a.wav"])
        window = win[0]
        resample_hbox = window.prefs.sensitive_widgets["resample_hbox"]

        for mime_type, resampled in (
            ("audio/ogg; codecs=opus", False),
            ("audio/x-flac", True),
        ):
            with self.subTest(mime_type=mime_type):
                window.prefs.change_mime_type(mime_type)
                self.assertEqual(resample_hbox.get_sensitive(), resampled)
                window.on_convert_button_clicked()
                self._wait_for_conversion_to_finish(window)
                task = window.converter_queue.all_tasks[0]
                self.assertIsNone(task.error)
                self.assertEqual("rate=8000" in task.command, resampled)

    def test_no_display(self):
        # https://bugs.launchpad.net/soundconverter/+bug/988259
        launch()  # tearDown closes this window
        with patch.object(Gdk.Display, "get_default", return_value=None):
            with self.assertRaises(SystemExit) as context:
                launch()
        self.assertEqual(context.exception.code, 1)

    def test_starts_with_invalid_pattern(self):
        # https://bugs.launchpad.net/soundconverter/+bug/1511153
        gio_settings = get_gio_settings()
        original = gio_settings.get_string("custom-filename-pattern")
        self.addCleanup(gio_settings.set_string, "custom-filename-pattern", original)
        gio_settings.set_int("name-pattern-index", len(basename_patterns) - 1)
        gio_settings.set_string("custom-filename-pattern", "{Track} - {")

        launch()
        prefs = win[0].prefs
        self.assertIn("Invalid filename pattern", prefs.example.get_text())

        # it is still possible to finish typing the pattern
        prefs.custom_filename.set_text("{Track} - {Title")
        self.assertIn("Invalid filename pattern", prefs.example.get_text())
        prefs.custom_filename.set_text("{Track} - {Title}")
        self.assertIn("01 - {Title}", prefs.example.get_text())


if __name__ == "__main__":
    unittest.main()
