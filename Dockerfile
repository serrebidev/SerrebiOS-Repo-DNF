FROM fedora:45
# rpm-build and the packaging tools, gcc and the Sona MUD sound libraries,
# then the sourceapps compilers: Go for Fenrir, CMake/Ninja for FastRoute
# and Whisper, autotools and the Fauxdacious plugin headers (the old
# packages-fauxdacious-build.txt list from SerrebiOS), Fenrir's native
# libraries, FastRoute's PipeWire/FFmpeg/curl/X11/GTK headers, and the
# Speech Dispatcher headers for OpenEVV. The SerrebiOS image itself
# carries none of this.
RUN dnf -y install rpm-build rpm-sign createrepo_c gnupg2 diffutils binutils minisign python3 cpio git curl jq \
    gcc gcc-c++ make golang cmake ninja-build autoconf automake libtool gettext-devel desktop-file-utils pkgconf-pkg-config \
    libevdev-devel libvterm-devel alsa-lib-devel libX11-devel \
    pipewire-devel libcurl-devel libavformat-free-devel libavcodec-free-devel libswresample-free-devel libavutil-free-devel gtk3-devel \
    speech-dispatcher-devel libsndfile-devel pulseaudio-libs-devel \
    'pkgconfig(sdl2)' 'pkgconfig(dbus-glib-1)' 'pkgconfig(gtk+-3.0)' 'pkgconfig(gdk-x11-3.0)' \
    'pkgconfig(gdk-pixbuf-2.0)' 'pkgconfig(glib-2.0)' 'pkgconfig(json-glib-1.0)' \
    qt6-qtbase-devel 'pkgconfig(Qt6Svg)' 'pkgconfig(Qt6Multimedia)' 'pkgconfig(x11)' 'pkgconfig(xcb-proto)' \
    'pkgconfig(adplug)' 'pkgconfig(libbinio)' 'pkgconfig(alsa)' 'pkgconfig(jack)' 'pkgconfig(libpulse)' \
    'pkgconfig(libpipewire-0.3)' 'pkgconfig(ampache_browser_1)' 'pkgconfig(faad2)' lame-devel \
    'pkgconfig(flac)' 'pkgconfig(fluidsynth)' 'pkgconfig(libavcodec)' 'pkgconfig(libavformat)' \
    'pkgconfig(libavutil)' 'pkgconfig(libswscale)' 'pkgconfig(libbs2b)' 'pkgconfig(libcddb)' \
    'pkgconfig(libcdio)' 'pkgconfig(libcdio_cdda)' 'pkgconfig(libcue)' 'pkgconfig(libcurl)' \
    'pkgconfig(libmms)' 'pkgconfig(libmodplug)' 'pkgconfig(libmpg123)' 'pkgconfig(libnotify)' \
    'pkgconfig(libopenmpt)' 'pkgconfig(libsidplayfp)' 'pkgconfig(libxml-2.0)' 'pkgconfig(lirc)' \
    'pkgconfig(neon)' 'pkgconfig(ogg)' 'pkgconfig(opus)' 'pkgconfig(opusfile)' 'pkgconfig(samplerate)' \
    'pkgconfig(sndfile)' 'pkgconfig(soxr)' 'pkgconfig(vorbis)' 'pkgconfig(vorbisenc)' \
    'pkgconfig(vorbisfile)' 'pkgconfig(wavpack)' 'pkgconfig(dvdread)' 'pkgconfig(dvdnav)' \
    'pkgconfig(gl)' glib2-devel libbsd-devel \
    && dnf clean all
