[![Build](https://github.com/kassoulet/soundconverter/actions/workflows/tests_docker.yml/badge.svg)](https://github.com/kassoulet/soundconverter/actions/workflows/tests_docker.yml) [![Build](https://github.com/kassoulet/soundconverter/actions/workflows/ruff.yml/badge.svg)](https://github.com/kassoulet/soundconverter/actions/workflows/ruff.yml)

# SoundConverter

<img align="left" src="data/soundconverter.png"> A simple sound converter
application for the GNOME environment. It reads anything the GStreamer library can
read, and writes **Ogg Vorbis**, **FLAC**, **Wave**, **MP3**, **Opus**, **WMA** and **M4A** (AAC
and Apple Lossless) files.

This application is somewhat less fast than various command line tools.
Not a whole lot, however, and not enough to make me worry about
performance for the foreseeable future. If you want ultimate
performance, the command line tools are always going to be preferable.

<p align="center">
    <img src="data/screenshot.png" alt="SoundConverter Screenshot"/>
</p>

<p align="center">
    <img src="data/screenshot_batch.png" alt="SoundConverter Screenshot"/>
</p>

## Building and Installation

Ubuntu and Arch packages exist in the official repositories.

Installing from source requires meson.

```bash
git clone https://github.com/kassoulet/soundconverter.git
cd soundconverter
git checkout main
meson setup builddir && meson install -C builddir

soundconverter
```

## Help

For command line args, see

```bash
soundconverter --help
gst-launch-1.0 --help-gst
```

and https://gstreamer.freedesktop.org/documentation/application-development/appendix/checklist-element.html


## Availability in Linux Distribution
[![Packaging status](https://repology.org/badge/vertical-allrepos/soundconverter.svg)](https://repology.org/project/soundconverter/versions)

## Testing

To start unittests, use

```bash
meson setup builddir && meson install -C builddir
meson test -C builddir
```

Before submitting patches or merge requests, please make sure the source code is well formatted and do not trigger lint errors:

```bash
ruff format soundconverter bin/soundconverter.py.in
ruff check  soundconverter bin/soundconverter.py.in
```

These checks can run automatically on each commit with [prek](https://github.com/j178/prek):

```bash
prek install
prek run --all-files
```

*You can also use the `black` formatter and `pylint` of course.*

## Copyright and Acknowledgements

Copyright 2004 Lars Wirzenius

Copyright 2005-2025 Gautier Portet

Copyright 2020-2025 Sezanzeb


Thanks to: Guillaume Bedot, Dominik Zabłotny, Noa Resare, Nil Gradisnik, Elias Autio, Thom Pischke, Qball Cow, Janis Blechert, Brendan Martens, Jason Martens, Wouter Stomp, Joe Wrigley, Jonh Wendell, Regis Floret, Toni Fiz, Seketeli Apelete, Cristiano Canguçu, Adolfo González Blázquez, Marc E., Tobias Kral, Hanno Böck, Pedro Alejandro López-Valencia, James Lee, Christopher Barrington-Leigh, Thomas Schwing, Remi Grolleau, Julien Gascard, Kamil Páral, Stefano Luciani, Martin Seifert, Claudio Saavedra, Ken Harris, Jon Arnold, Major Kong, Uwe Bugla


This program is free software; you can redistribute it and/or modify it
under the terms of the GNU General Public License as published by the
Free Software Foundation; version 3 of the License.

This program is distributed in the hope that it will be useful, but
WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General
Public License for more details.

You should have received a copy of the GNU General Public License along
with this program; if not, write to the Free Software Foundation, Inc.,
59 Temple Place, Suite 330, Boston, MA 02111-1307 USA

