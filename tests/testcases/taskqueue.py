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

import threading
import time
import unittest
from unittest.mock import Mock, patch

from gi.repository import GLib, Gst
from util import reset_settings

from soundconverter.util.settings import get_gio_settings
from soundconverter.util.task import Task
from soundconverter.util.taskqueue import TaskQueue, Timer


def iterate_pending():
    """Handle all events that are waiting in the main loop."""
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)


def wait_until(condition, timeout=10):
    """Handle events until the condition is met.

    Unlike sleeping for a fixed time, this also works on a slow computer.
    """
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > end:
            raise AssertionError(f"Condition not met after {timeout}s")
        iterate_pending()
        time.sleep(0.005)


class SyncSleepTask(Task):
    """Task that does nothing.

    Multiple of those tasks can't run in parallel.
    """

    def __init__(self):
        super().__init__()

    def get_progress(self):
        """Fraction of how much of the task is completed."""
        # it's blocking anyways, so progress cannot be asked for
        # until the end.
        return 1, 1

    def cancel(self):
        pass

    def run(self):
        time.sleep(0.1)
        self.emit("done")

    def pause(self):
        # cannot be paused
        pass

    def resume(self):
        pass


class AsyncSleepTask(Task):
    """Task that does nothing as well, but this time asynchronously.

    Can run in parallel. This is just an example on how a Task might work.
    """

    def __init__(self):
        self.progress = 0
        self.paused = False
        self.cancelled = False
        self.resume_event = threading.Event()
        self.thread = None
        super().__init__()

    def get_progress(self):
        """Fraction of how much of the task is completed."""
        return self.progress, 1

    def async_stuff(self, bus):
        """Sleep for some time and emit an event for GLib."""
        # sleep for a total of 0.25s, simulate some sort of task that can
        # be paused.
        self.progress = 0
        while self.progress < 1:
            if self.paused:
                # wait for the resume event
                self.resume_event.wait()
                self.resume_event.clear()
            time.sleep(0.025)
            if self.cancelled:
                # don't post the msg to the bus,
                # because that would indicate success
                return
            self.progress += 0.1
        self.progress = 1

        # GLib has an event loop (possibly very similar to the one in node.js)
        # which, from my uneducated perspective, looks like it calls the
        # functions passed to idle_add and bus.connect as soon as it can
        # during some gtk main iterations.
        # Trigger calling done during the next gtk iterations:

        # this is also what gstreamer pipelines emit when they are done
        msg_type = Gst.MessageType(Gst.MessageType.EOS)
        msg = Gst.Message.new_custom(msg_type, None, None)
        bus.post(msg)

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False
        self.resume_event.set()

    def cancel(self):
        self.cancelled = True
        self.progress = 0
        # make sure to not block cancelling because of the pause
        self.resume()

    def run(self):
        self.cancelled = False
        bus = Gst.Bus()
        bus.connect("message", self.done)
        bus.add_signal_watch()
        self.thread = threading.Thread(target=self.async_stuff, args=(bus,))
        self.thread.start()
        # don't do thread.join, because that would block the main thread

    def done(self, bus, message):
        """Write down that it is finished and call the callback."""
        self.running = False
        super().done()


class SyncSleepTaskTest(unittest.TestCase):
    def test(self):
        """Checks if basic Task class functions are working properly."""
        task = SyncSleepTask()
        done = Mock()
        task.connect("done", done)
        task.run()
        done.assert_called_with(task)


class AsyncSleepTaskTest(unittest.TestCase):
    """Checks if async Task class functions are working properly."""

    def test_pause_resume(self):
        task = AsyncSleepTask()
        self.assertEqual(task.get_progress()[0], 0)
        done = Mock()
        task.connect("done", done)

        task.run()
        wait_until(lambda: task.get_progress()[0] > 0)
        self.assertLess(task.get_progress()[0], 1)
        done.assert_not_called()

        task.pause()
        # longer than the task needs to complete
        time.sleep(0.4)
        iterate_pending()
        self.assertGreater(task.get_progress()[0], 0)
        self.assertLess(task.get_progress()[0], 1)
        done.assert_not_called()

        task.resume()
        wait_until(lambda: done.called)
        done.assert_called_once_with(task)
        self.assertEqual(task.get_progress()[0], 1)

    def test_cancel_run(self):
        task = AsyncSleepTask()
        done = Mock()
        task.connect("done", done)

        task.run()
        wait_until(lambda: task.get_progress()[0] > 0)
        done.assert_not_called()

        task.cancel()
        task.thread.join()
        iterate_pending()
        done.assert_not_called()

        task.run()
        done.assert_not_called()

        wait_until(lambda: done.called)
        done.assert_called_once_with(task)


class AsyncMulticoreTaskQueueTest(unittest.TestCase):
    """Example closest to the real world, should be tested well."""

    def setUp(self):
        get_gio_settings().set_boolean("limit-jobs", True)
        self.num_tasks = 5
        q = TaskQueue()
        for i in range(self.num_tasks):
            q.add(AsyncSleepTask())
            self.assertEqual(len(q.done), 0)
            self.assertEqual(q.pending.qsize(), i + 1)
            self.assertEqual(len(q.running), 0)
        self.assertEqual(q.pending.qsize(), self.num_tasks)
        self.q = q

    def tearDown(self):
        self.q = None

    def test_queue_multiple_async(self):
        self.num_jobs = 2
        get_gio_settings().set_int("number-of-jobs", self.num_jobs)

        self.q.run()
        self.assertEqual(len(self.q.done), 0)
        # simultaneously running tasks are limited:
        self.assertEqual(self.q.pending.qsize(), self.num_tasks - self.num_jobs)
        self.assertEqual(len(self.q.running), self.num_jobs)

        # in the ui, some gtk iterations are performed to keep the ui
        # responsive while waiting for all tasks to finish.
        loop = GLib.MainLoop()
        context = loop.get_context()
        # call functions that are added to the event loop
        while len(self.q.done) < self.num_tasks:
            # since only two tasks can be done at a time, after an iteration
            # new tasks are put into running state. So iteration has to be
            # called multiple times
            context.iteration(True)

        self.assertEqual(len(self.q.done), self.num_tasks)
        self.assertEqual(self.q.pending.qsize(), 0)
        self.assertEqual(len(self.q.running), 0)

    @patch("soundconverter.util.taskqueue.time.time")
    def test_pause_resume(self, now):
        # the durations are checked with a fake clock, the tasks really run
        now.return_value = 100
        self.num_jobs = 5
        get_gio_settings().set_int("number-of-jobs", self.num_jobs)

        self.assertEqual(self.q.get_progress()[0], 0)
        self.assertEqual(self.q.pending.qsize(), self.num_tasks)
        self.assertEqual(len(self.q.running), 0)
        self.assertEqual(len(self.q.done), 0)
        self.assertEqual(self.q.get_duration(), 0)

        self.q.run()
        self.assertFalse(self.q.paused)
        self.assertEqual(self.q.pending.qsize(), self.num_tasks - self.num_jobs)
        self.assertEqual(len(self.q.running), self.num_jobs)

        wait_until(lambda: all(t.get_progress()[0] > 0 for t in self.q.running))
        now.return_value = 110
        self.assertEqual(self.q.get_duration(), 10)
        self.assertGreater(self.q.get_progress()[0], 0)
        self.assertLess(self.q.get_progress()[0], 1)
        self.assertGreater(self.q.running[0].get_progress()[0], 0)
        self.assertLess(self.q.running[0].get_progress()[0], 1)
        self.assertGreater(self.q.running[0].get_progress()[0], 0)
        self.assertLess(self.q.running[0].get_progress()[0], 1)
        self.assertEqual(len(self.q.get_progress()[1]), self.num_tasks)

        self.q.pause()
        self.assertTrue(self.q.paused)
        self.assertEqual(self.q.pending.qsize(), self.num_tasks - self.num_jobs)
        self.assertEqual(len(self.q.running), self.num_jobs)

        # after some time and running all accumulated glib events and stuff,
        # no job should be finished due to them being paused
        time.sleep(0.4)
        now.return_value = 150
        iterate_pending()
        self.assertGreater(self.q.get_progress()[0], 0)
        self.assertLess(self.q.get_progress()[0], 1)
        self.assertGreater(self.q.running[0].get_progress()[0], 0)
        self.assertLess(self.q.running[0].get_progress()[0], 1)
        self.assertEqual(len(self.q.get_progress()[1]), self.num_tasks)

        self.assertEqual(self.q.pending.qsize(), self.num_tasks - self.num_jobs)
        self.assertEqual(len(self.q.running), self.num_jobs)

        # the pause is not included
        self.assertEqual(self.q.get_duration(), 10)

        self.q.resume()
        self.assertEqual(self.q.get_duration(), 10)
        self.assertFalse(self.q.paused)
        # even after resuming, time has to pass
        self.assertEqual(self.q.pending.qsize(), self.num_tasks - self.num_jobs)
        self.assertEqual(len(self.q.running), self.num_jobs)

        self.assertGreater(self.q.get_progress()[0], 0)
        self.assertLess(self.q.get_progress()[0], 1)
        self.assertGreater(self.q.running[0].get_progress()[0], 0)
        self.assertLess(self.q.running[0].get_progress()[0], 1)
        self.assertEqual(len(self.q.get_progress()[1]), self.num_tasks)

        # wait until the queue is completely done
        now.return_value = 155
        wait_until(lambda: len(self.q.done) == self.num_tasks)

        self.assertEqual(len(self.q.done), self.num_tasks)
        self.assertEqual(self.q.pending.qsize(), 0)
        self.assertEqual(len(self.q.running), 0)
        self.assertEqual(self.q.get_progress()[0], 1)
        self.assertEqual(self.q.done[0].get_progress()[0], 1)

        self.assertEqual(self.q.get_duration(), 15)
        now.return_value = 200
        self.assertEqual(self.q.get_duration(), 15)
        self.assertEqual(len(self.q.get_progress()[1]), self.num_tasks)

    def test_cancel_run(self):
        # all tasks are running at once
        self.num_jobs = 5
        get_gio_settings().set_int("number-of-jobs", self.num_jobs)

        self.assertEqual(len(self.q.done), 0)
        self.assertEqual(self.q.pending.qsize(), self.num_tasks)
        self.assertEqual(len(self.q.running), 0)
        self.assertEqual(self.q.get_progress()[0], 0)
        self.assertEqual(self.q.get_duration(), 0)

        self.q.run()
        self.assertEqual(len(self.q.done), 0)
        self.assertEqual(self.q.pending.qsize(), self.num_tasks - self.num_jobs)
        self.assertEqual(len(self.q.running), self.num_jobs)

        tasks = list(self.q.running)
        wait_until(lambda: all(t.get_progress()[0] > 0 for t in tasks))
        self.assertGreater(self.q.get_duration(), 0)
        self.assertGreater(self.q.get_progress()[0], 0)
        self.assertLess(self.q.get_progress()[0], 1)

        self.q.cancel()
        self.assertEqual(self.q.get_duration(), 0)
        self.assertEqual(len(self.q.done), 0)
        self.assertEqual(self.q.pending.qsize(), self.num_tasks)
        self.assertEqual(len(self.q.running), 0)
        self.assertEqual(self.q.get_progress()[0], 0)

        # after some time and running all accumulated glib events and stuff,
        # no job should be finished due to them not running anymore.
        for task in tasks:
            task.thread.join()
        iterate_pending()

        self.assertEqual(self.q.get_duration(), 0)
        self.assertEqual(len(self.q.done), 0)
        self.assertEqual(self.q.pending.qsize(), self.num_tasks)
        self.assertEqual(len(self.q.running), 0)
        self.assertEqual(self.q.get_progress()[0], 0)

        self.q.run()
        # even after resuming, time has to pass, because the previous progress
        # was reset.
        wait_until(lambda: self.q.get_progress()[0] > 0)

        self.assertGreater(self.q.get_duration(), 0)
        self.assertEqual(len(self.q.done), 0)
        self.assertEqual(self.q.pending.qsize(), self.num_tasks - self.num_jobs)
        self.assertEqual(len(self.q.running), self.num_jobs)
        self.assertGreater(self.q.get_progress()[0], 0)
        self.assertLess(self.q.get_progress()[0], 1)

        wait_until(lambda: len(self.q.done) == self.num_tasks)

        self.assertEqual(len(self.q.done), self.num_tasks)
        self.assertEqual(self.q.pending.qsize(), 0)
        self.assertEqual(len(self.q.running), 0)
        self.assertEqual(self.q.get_progress()[0], 1)
        self.assertGreater(self.q.get_duration(), 0.2)


class TaskQueueTest(unittest.TestCase):
    def tearDown(self):
        reset_settings()

    def test_queue_single(self):
        """A TaskQueue only consisting of synchronous tasks."""
        get_gio_settings().set_boolean("limit-jobs", True)
        get_gio_settings().set_int("number-of-jobs", 1)
        q = TaskQueue()

        q.add(SyncSleepTask())
        self.assertEqual(q.pending.qsize(), 1)
        self.assertEqual(len(q.running), 0)

        q.add(SyncSleepTask())
        self.assertEqual(q.pending.qsize(), 2)
        self.assertEqual(len(q.running), 0)

        q.run()
        self.assertEqual(q.pending.qsize(), 0)
        self.assertEqual(len(q.running), 0)

    def test_queue_single_async(self):
        get_gio_settings().set_boolean("limit-jobs", True)
        get_gio_settings().set_int("number-of-jobs", 1)
        q = TaskQueue()

        q.add(AsyncSleepTask())
        self.assertEqual(len(q.done), 0)
        self.assertEqual(q.pending.qsize(), 1)
        self.assertEqual(len(q.running), 0)
        self.assertEqual(q.get_duration(), 0)

        q.run()
        self.assertEqual(len(q.done), 0)
        self.assertEqual(q.pending.qsize(), 0)
        self.assertEqual(len(q.running), 1)

        # in the ui, some gtk iterations are performed to keep the ui
        # responsive while waiting for all tasks to finish.
        loop = GLib.MainLoop()
        context = loop.get_context()
        # call functions that are added to the event loop. In this case,
        # the listeners for messages from our AsyncSleepTask
        # wait until the queue is completely done
        while len(q.done) < 1:
            # this blocks until bus.post(msg) is called:
            context.iteration(True)

        self.assertEqual(len(q.done), 1)
        self.assertEqual(q.pending.qsize(), 0)
        self.assertEqual(len(q.running), 0)
        self.assertGreater(q.get_duration(), 0.2)


class CancelTest(unittest.TestCase):
    def test_cancel_before_start(self):
        """Tasks that didn't start yet when canceling should not run."""
        task = SyncSleepTask()
        task.run = Mock()
        queue = TaskQueue()
        queue.add(task)
        queue.start_next()
        queue.cancel()
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        task.run.assert_not_called()

        queue.start_next()
        while context.pending():
            context.iteration(False)
        task.run.assert_called_once()


class TestTimer(unittest.TestCase):
    def test_multiple_pauses(self):
        timer = Timer()
        with patch("soundconverter.util.taskqueue.time.time") as now:
            now.return_value = 0
            timer.start()
            for start, end in [(10, 60), (70, 90)]:
                now.return_value = start
                timer.pause()
                now.return_value = end
                timer.resume()
            now.return_value = 100
            self.assertEqual(timer.get_duration(), 30)
            timer.pause()
            now.return_value = 200
            self.assertEqual(timer.get_duration(), 30)

    @patch("soundconverter.util.taskqueue.time.time")
    def test(self, now):
        now.return_value = 0
        timer = Timer()
        now.return_value = 10
        self.assertEqual(timer.get_duration(), 0)
        timer.start()
        self.assertEqual(timer.get_duration(), 0)
        now.return_value = 20
        self.assertEqual(timer.get_duration(), 10)
        timer.pause()
        now.return_value = 30
        self.assertEqual(timer.get_duration(), 10)
        timer.resume()
        now.return_value = 40
        self.assertEqual(timer.get_duration(), 20)
        timer.stop()
        now.return_value = 50
        self.assertEqual(timer.get_duration(), 20)
        timer.reset()
        self.assertEqual(timer.get_duration(), 0)
        timer.start()
        now.return_value = 60
        self.assertEqual(timer.get_duration(), 10)


if __name__ == "__main__":
    unittest.main()
