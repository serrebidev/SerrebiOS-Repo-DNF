FROM fedora:45
# Leave a mirror that sends less than 300 kB/s for 15 seconds. One slow mirror held a build up for 40 minutes.
RUN printf 'minrate=300k\ntimeout=15\n' >>/etc/dnf/dnf.conf
# Repeat a download when a server has a short problem. One error 503 from GitHub stopped a build of FastSMRW.
RUN printf 'retry = 5\nretry-all-errors\n' >/root/.curlrc
# rpm-build and the packaging tools, gcc and the Sona MUD sound libraries,
# then the sourceapps compilers: Go for Fenrir, CMake/Ninja for FastRoute
# and Whisper, autotools and the Fauxdacious plugin headers (the old
# packages-fauxdacious-build.txt list from SerrebiOS), Fenrir's native
# libraries, FastRoute's PipeWire/FFmpeg/curl/X11/GTK headers, the
# Speech Dispatcher headers for OpenEVV, and Rust and Python's build tools for umu, and Qt's tools
# and the X11 input headers for AntiMicroX, and Clang, SCons, PHP and the ATK headers for OSARA, and D-Bus, OpenSSL, glibmm, hidapi for HeadsetControl, session management and picture formats for PortkeyDrop. The SerrebiOS image itself
# carries none of this.
# The Sona apps need the X11, font, OpenAL and plugin headers for SonoBus and Sona Studio, Godot for Space Battles and
# WordNet for Fun with Language. Whisper's graphics card support needs the Vulkan headers and glslc. Prism's bridge needs Wine's compiler and MinGW.
RUN dnf -y install rpm-build rpm-sign createrepo_c gnupg2 diffutils binutils minisign python3 cpio git curl jq \
    dnf5-plugins nasm patchelf gcc gcc-c++ make golang cmake ninja-build meson autoconf automake libtool gettext-devel desktop-file-utils pkgconf-pkg-config \
    libevdev-devel libvterm-devel alsa-lib-devel libX11-devel \
    pipewire-devel libcurl-devel libavformat-free-devel libavcodec-free-devel libswresample-free-devel libavutil-free-devel gtk3-devel \
    clang python3-scons php-cli atk-devel at-spi2-atk-devel glib2-devel \
    extra-cmake-modules qt6-qttools-devel libXi-devel libXtst-devel itstool \
    cargo dbus-devel openssl-devel glibmm2.68-devel libSM-devel libjpeg-turbo-devel libtiff-devel expat-devel scdoc hidapi-devel python3-devel python3-pip python3-build python3-installer python3-hatchling python3-hatch-vcs \
    speech-dispatcher-devel libsndfile-devel pulseaudio-libs-devel \
    libXinerama-devel libXrandr-devel libXcursor-devel libXcomposite-devel freetype-devel fontconfig-devel openal-soft-devel rnnoise-devel ladspa-devel clap-devel \
    wine-devel mingw64-gcc mingw32-gcc \
    glslc vulkan-headers vulkan-loader-devel spirv-headers-devel \
    unzip godot wordnet hunspell-en-US python3-pyphen python3-numpy \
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
# Programs built on Ubuntu ask for libjpeg.so.8, which Fedora leaves out. This is Fedora's own source
# with that interface. BUILD replaces the build date, which would make every build look like an update.
RUN mkdir -p /tmp/jpeg/source && cd /tmp/jpeg && dnf -q download --source libjpeg-turbo \
    && rpm2cpio libjpeg-turbo-*.src.rpm | cpio -idm --quiet && tar xf libjpeg-turbo-*.tar.gz -C source --strip-components=1 \
    && cmake -S source -B build -DWITH_JPEG8=1 -DENABLE_STATIC=0 -DCMAKE_BUILD_TYPE=Release -DBUILD=serrebios \
    && make -s -C build -j"$(nproc)" jpeg && strip -s -R .note.gnu.build-id -o /usr/local/lib/libjpeg.so.8 build/libjpeg.so.8 \
    && rm -r /tmp/jpeg
