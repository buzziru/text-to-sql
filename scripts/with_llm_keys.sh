#!/bin/bash
# Doppler에서 Claude와 OpenRouter의 키를 받아 이 명령에만 넘긴다. 값은 출력하지 않는다.
keys=$(curl -sSf 'https://api.doppler.com/v3/configs/config/secrets/download?project=text-to-sql&config=dev&format=json' |
  python3 -I -c "import json,sys;d=json.load(sys.stdin);print(d['ANTHROPIC_API_KEY'],d['OPENROUTER_API'])") || exit 1
ANTHROPIC_API_KEY="${keys% *}" OPENROUTER_API="${keys#* }" exec "$@"
