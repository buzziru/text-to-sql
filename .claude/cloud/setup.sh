#!/bin/bash
# 클라우드 환경 설정의 Setup script 칸에 이 파일의 내용을 넣는다.
# 허용 도메인에 www.kaggle.com을 더해야 한다. 실패해도 세션이 열리도록 0으로 끝내고,
# 갖추지 못한 것은 세션을 시작할 때 start.sh가 다시 갖추거나 알린다.
git clone -q --depth 1 https://github.com/buzziru/text-to-sql /opt/text-to-sql &&
  bash /opt/text-to-sql/.claude/cloud/prepare.sh
exit 0
