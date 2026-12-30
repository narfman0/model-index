FROM python:3.13-slim-trixie
# 7zip-rar (non-free) reads RAR5, which plain 7zip on Debian does not.
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends 7zip 7zip-rar libegl1 libgl1 libgl1-mesa-dri libglx-mesa0 libxrender1 libxext6 libx11-6 libxcursor1 \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir pyvista pillow trimesh networkx lxml pycollada
ENV LANG=C.UTF-8 PYTHONUNBUFFERED=1 PYVISTA_OFF_SCREEN=true HOME=/tmp
