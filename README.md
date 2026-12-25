# 주식 매매 타이밍 — GitHub Pages 정적 대시보드

국내/미국 12종 종목의 일봉 시세로 **매매 타이밍 참고 지표**(4관점 스코어카드 · 가격 안전장치 ·
매수/매도 4조건 · 매크로 방어 프레임 · 6축 공포탐욕 지수)를 한 화면에 보여 주는 무료 정적 웹페이지입니다.
서버나 로그인 없이 GitHub Pages에서 바로 열립니다.

- 페이지: `index.html` (단일 파일, 외부 라이브러리 없음)
- 데이터: `data.json` (같은 폴더) — GitHub Actions가 매일 09:00 KST에 자동 갱신

## 구성

| 경로 | 설명 |
| --- | --- |
| `index.html` | 4탭 UI (종합 · 차트 · 매크로·심리 · 스코어). `data.json`을 읽어 렌더링 |
| `data.json` | 12종 기본 종목 일봉(최근 250봉) + 매크로/공포탐욕 데이터 |
| `fetch_data.py` | Yahoo Finance에서 최신 데이터를 받아 `data.json` 생성 (`requests`만 사용) |
| `app.py` | 분석 로직 원본 (지표 계산 · 스코어 · 매크로 판단) — `fetch_data.py`가 그대로 재사용 |
| `.github/workflows/update-data.yml` | 매일 00:00 UTC(09:00 KST) + 수동 실행(`workflow_dispatch`)으로 `data.json` 자동 커밋 |
| `tests/test_static_page.py` | 정적 페이지 동작 검증 스크립트 (선택: `pip install quickjs`) |

## 동작 범위

- 기본 12종(삼성전자, SK하이닉스, KODEX 코스닥150, NAVER, 현대차, 알파벳 A, 엔비디아, 애플,
  마이크로소프트, 테슬라, 아마존, 나스닥100 QQQ)을 자유롭게 전환·삭제·검색(12종 내 필터)할 수 있습니다.
- 차트: 일봉 캔들 + 이동평균/볼린저/신호/기준선/로그 토글, 기간(60·120·250봉), 확대·축소·이동.
  주봉·월봉은 일봉을 묶어 계산한 참고 차트이며 점수·기준선·신호는 일봉 기준입니다.
- 관심종목(★)과 삭제 상태는 브라우저 `localStorage`에만 저장됩니다.
- 정적 버전이므로 실시간 조회가 아니라 `data.json` 기준 시각의 데이터를 보여 줍니다.

## 데이터 직접 갱신

```bash
pip install requests
python fetch_data.py
```

## 면책

본 페이지의 지표·신호는 공개 시세(Yahoo Finance) 기반의 투자 참고용 정보이며 매매 권유가 아닙니다.
투자 판단과 책임은 본인에게 있습니다.
