#!/bin/bash
# Doppler에서 OpenRouter 키를 받아 이 명령에만 넘긴다. 값은 출력하지 않는다.
key=$(curl -sSf 'https://api.doppler.com/v3/configs/config/secret?project=text-to-sql&config=dev&name=OPENROUTER_API' |
  python3 -I -c "import json,sys;print(json.load(sys.stdin)['value']['computed'])") || exit 1
OPENROUTER_API="$key" exec "$@"
