#!/usr/bin/env bash
# bjvnet: project editor
# SPDX-License-Identifier: MIT
set -eu

script=$(realpath -- "${BASH_SOURCE[0]}")
definition="$(dirname -- "$script")/environment.json"
if [[ ! -r $definition || ! -f $definition ]]; then
    printf '프로젝트 설정 파일을 읽을 수 없습니다: %s\n' "$definition" >&2
    exit 1
fi

gui=${BJVNET_GUI:-bjvnet-gui}
if ! command -v -- "$gui" >/dev/null; then
    printf '%s\n' 'bjvnet-gui를 찾을 수 없습니다. 설치한 가상환경을 활성화하거나 BJVNET_GUI에 실행 파일 경로를 지정하세요.' >&2
    exit 1
fi
exec "$gui" --environment "$definition"
