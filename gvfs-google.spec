Name:          serrebios-gvfs-google
Version:       @VERSION@
Release:       @RELEASE@%{?dist}
Summary:       Google Drive in the file manager, through Online Accounts
License:       LGPL-2.0-or-later
URL:           https://gitlab.gnome.org/GNOME/gvfs/-/merge_requests/323
Source0:       gvfs-%{version}.tar.xz
Patch0:        gvfs-google.patch
BuildRequires: gcc meson gettext-devel libgcrypt-devel
BuildRequires: pkgconfig(glib-2.0) pkgconfig(gsettings-desktop-schemas) pkgconfig(goa-1.0)
BuildRequires: pkgconfig(json-glib-1.0) pkgconfig(libsoup-3.0) pkgconfig(libsecret-1) pkgconfig(gcr-4) systemd-devel
Requires:      gvfs%{?_isa} >= %{version}
Requires:      gvfs-goa%{?_isa} gvfs-fuse%{?_isa}
Requires:      gnome-online-accounts%{?_isa} >= @ACCOUNTS@
Requires:      gnome-online-accounts-gtk%{?_isa} >= @WINDOW@

%description
The part of GVfs that opens Google Drive, which Fedora no longer has. Add a Google account in Online Accounts,
and its files appear in the file manager.


%prep
%autosetup -n gvfs-%{version} -p1

%build
%meson -Dgoogle=true -Dgoa=true -Dadmin=false -Dafc=false -Dcdda=false -Ddnssd=false -Dgphoto2=false -Dhttp=false \
    -Dmtp=false -Dnfs=false -Donedrive=false -Dsmb=false -Dudisks2=false -Dbluray=false -Dfuse=false -Dlibusb=false \
    -Dgudev=false -Dsftp=false -Dlogind=false
%meson_build

%install
%meson_install
# Fedora's gvfs has the rest.
find %{buildroot} ! -type d ! -name gvfsd-google ! -name google.mount ! -name org.gnome.system.googledrive.gschema.xml -delete
find %{buildroot} -type d -empty -delete

%files
%license COPYING
%{_libexecdir}/gvfsd-google
%{_datadir}/gvfs/mounts/google.mount
%{_datadir}/glib-2.0/schemas/org.gnome.system.googledrive.gschema.xml
