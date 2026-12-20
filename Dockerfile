FROM fedora:45
RUN dnf -y install rpm-build rpm-sign createrepo_c gnupg2 diffutils binutils minisign python3 cpio && dnf clean all
