# S&P 500 시가총액 상위 100 Wilder RSI(14) 일일 스크리너

S&P 500 구성 기업 중 시가총액 상위 100개 기업을 대상으로 매일 미국 정규장(NYSE) 마감 후 **Wilder RSI(14)**를 직접 계산해 과매수(≥ 70)·과매도(≤ 30) 종목을 스크리닝하고, 직전 실제 거래일과 비교·누적 기록하여 **한국어 리포트를 디스코드(또는 텔레그램)로 자동 발송**하는 Python + GitHub Actions 프로젝트입니다.

---

## 🤖 AI 에이전트용 자동 셋업 가이드 (For AI Agents)

> **사용자가 이 README 링크를 주며 "내 디스코드로 매일 알림 오게 설정해 줘"라고 요청했다면, AI 에이전트는 아래 절차를 순서대로 진행하세요.**

### 1단계: 사용자에게 필요한 정보 2가지 확인
1. **디스코드 웹훅 URL (`DISCORD_WEBHOOK_URL`)**
   - 사용자가 아직 없다면 아래 30초 발급 방법을 안내하세요:
     1. 알림을 받을 디스코드 서버 채널 옆 **톱니바퀴(채널 편집)** 클릭
     2. **연동 → 웹후크 → 새 웹후크 → 웹후크 URL 복사** (`https://discord.com/api/webhooks/...`)
2. **자동 실행 방식 선택 (기본 권장: GitHub Actions)**
   - **GitHub Actions (권장):** PC가 꺼져 있어도 매주 화~토 오후 2시 7분(KST) 이후 자동 실행.
   - **로컬 PC 실행:** Windows 작업 스케줄러 또는 macOS/Linux cron으로 실행.

### 2단계: 리포지토리 복제(Fork) 또는 로컬 테스트
- **GitHub Actions로 배포할 경우:**
  - 사용자에게 이 리포지토리를 본인 GitHub 계정으로 **Fork**하도록 안내하거나(`https://github.com/DiskBraKe0/sp500-rsi-screener/fork`), 새 리포지토리에 코드를 푸시합니다.
  - *(선택)* 기존 누적 기록을 초기화하고 싶다면 `data/history.json`을 `{"schema_version": 1, "records": {}}`로 비우고 `reports/` 안의 기존 `.md` 파일을 삭제한 뒤 커밋합니다.
- **로컬에서 먼저 디스코드 발송 테스트를 할 경우:**
  - 프로젝트 루트에 `.env` 파일을 생성하고 아래 한 줄을 저장합니다 (`.env`는 `.gitignore`에 포함되어 있으므로 절대 Git에 커밋하지 마세요):
    ```env
    DISCORD_WEBHOOK_URL=사용자의_웹훅_URL
    ```
  - 가상환경 생성 후 패키지 설치 및 실행:
    ```bash
    python -m venv .venv
    pip install -r requirements.txt
    python main.py
    ```

### 3단계: GitHub Secrets 등록 및 워크플로 테스트
1. 사용자의 리포지토리에서 **Settings → Secrets and variables → Actions → New repository secret**으로 이동해 아래 Secret을 등록하도록 안내(또는 `gh secret set` 실행):
   - **Name:** `DISCORD_WEBHOOK_URL`
   - **Secret:** 사용자의 디스코드 웹훅 URL
   - *(텔레그램을 원할 경우 `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`를 동일하게 등록)*
2. **Settings → Actions → General → Workflow permissions**가 `Read and write permissions`인지 확인합니다. (`.github/workflows/daily_rsi.yml`에도 `permissions: contents: write`가 선언되어 있습니다.)
3. **Actions** 탭 → **Daily S&P 500 Top 100 Wilder RSI(14) Screener** → **Run workflow**를 수동 실행해 초록색 체크(✅)와 디스코드 메시지 도착을 확인합니다.

### AI 에이전트 주의사항
- **보안:** `.env` 파일이나 웹훅 URL은 절대 코드나 커밋 히스토리에 포함하지 마세요.
- **스케줄:** `.github/workflows/daily_rsi.yml`의 cron은 Yahoo Finance 일봉(`1d`) 확정 시점(미국 동부 자정 이후)에 맞춰 `7 5 * * 2-6` (매주 화~토 오후 2시 7분 KST / 05:07 UTC)로 설정되어 있습니다.
- **권한 문제 시:** 로컬에서 `git push` 시 `Repository not found`가 발생하면 기존 캐시된 다른 GitHub 계정 때문일 수 있으므로 `git remote set-url origin https://<사용자아이디>@github.com/<사용자아이디>/<리포명>.git`으로 변경해 로그인 창을 유도하세요.

---

## 주요 기능

1. **NYSE 정규장 개장 여부 확인 (`src/market_calendar.py`)**
   - `exchange_calendars`(XNYS)를 사용해 실행 시점 기준 직전 미국 영업일이 실제 정규장 개장일이었는지 확인합니다.
   - 공휴일·임시 휴장일인 경우 스크리닝을 중단하고 **한국어 휴장 사유**만 리포트로 생성·발송합니다.
2. **S&P 500 구성 종목 수집 및 복수 클래스 통합 (`src/constituents.py`)**
   - Wikipedia S&P 500 목록을 기본으로 조회하고, 장애 시 GitHub Datasets CSV를 백업 소스로 사용합니다.
   - Alphabet(`GOOGL`/`GOOG`), Fox(`FOXA`/`FOX`), News Corp(`NWSA`/`NWS`) 등 동일 기업의 복수 클래스 주식(SEC CIK 및 명시적 매핑)을 하나의 기업 단위로 통합합니다.
   - 대표 티커(예: `GOOGL`, `FOXA`, `NWSA`)를 일관되게 지정하며, Yahoo Finance의 기업 전체 시가총액을 중복 합산 없이 반영합니다.
3. **Wilder RSI(14) 직접 계산 (`src/rsi.py`)**
   - 정규장 일봉 종가(`Close`, `auto_adjust=False`)를 기준으로 최소 60거래일 이상(기본 180일 캘린더 기간 조회)을 확보한 뒤 Wilder 방식(초기 14일 SMA + 이후 RMA/EWMA `alpha = 1/14`)으로 RSI(14)를 직접 계산합니다.
4. **직전 실제 거래일 대비 비교 및 누적 저장 (`src/history.py`)**
   - 매일의 실행 결과를 `data/history.json`에 누적 저장합니다.
   - 직전 실제 거래일 기록과 비교하여 **신규 진입 / 유지 / 이탈** 종목을 구분하고, **이탈 종목**은 별도 표로 `전일 RSI → 당일 RSI`, `전일 종가 → 당일 종가`, **주가 상승/하락 여부**를 명시합니다.
5. **데이터 재검증 및 무결성 원칙 (`src/market_data.py`)**
   - 일괄 조회에서 누락·실패·결측치가 발생한 종목은 개별 티커 재조회 및 재시도(exponential backoff)로 재검증합니다.
   - 확인하지 못한 데이터는 절대 추정하거나 임의로 채우지 않으며, 리포트 하단에 **검증 완료 기업 수**와 **미확인 기업 수 및 티커 목록**을 명시합니다.
6. **리포트 저장 및 디스코드/텔레그램 알림 (`src/report.py`, `src/notifier.py`)**
   - 매 실행 시 `reports/YYYY-MM-DD.md`로 한국어 마크다운 리포트를 저장합니다.
   - `DISCORD_WEBHOOK_URL` 환경변수가 설정되어 있으면 디스코드 웹훅으로 자동 발송합니다(1,900자 단위 자동 분할).
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`도 함께 지원하며, Secrets 미설정 시 콘솔 출력과 파일 저장만 정상 수행합니다.

---

## 디렉터리 구조

```text
sp500-rsi-screener/
├── .github/
│   └── workflows/
│       └── daily_rsi.yml       # 화~토 오후 2시 7분 KST 자동 실행 + 수동 실행 워크플로
├── data/
│   └── history.json            # 일별 스크리닝 결과 누적 저장소 (자동 커밋)
├── reports/
│   └── YYYY-MM-DD.md           # 일별 한국어 마크다운 리포트 (자동 커밋)
├── src/
│   ├── __init__.py
│   ├── config.py               # 상수, 복수 클래스 매핑, 경로 설정
│   ├── market_calendar.py      # NYSE 개장 여부 및 공휴일 한국어 사유 판별
│   ├── constituents.py         # S&P 500 구성 종목 파싱 및 복수 클래스 통합
│   ├── market_data.py          # 시총 상위 100 선정, 일봉 수집 및 재검증
│   ├── rsi.py                  # Wilder RSI(14) 직접 계산
│   ├── history.py              # history.json 관리 및 직전 거래일 비교
│   ├── report.py               # 한국어 마크다운 리포트 생성
│   └── notifier.py             # 디스코드/텔레그램 알림 발송
├── main.py                     # CLI 진입점 및 전체 파이프라인 실행
├── requirements.txt
├── .gitignore
└── README.md
```

---

## 로컬 실행 방법

```bash
# 1. 가상환경 생성 및 패키지 설치 (Python 3.11+ 권장, 3.10+ 호환)
python -m venv .venv
source .venv/bin/activate      # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. 직전 미국 영업일 기준 자동 실행 (Secrets 미설정 시 콘솔 출력 + 파일 저장만 수행)
python main.py

# 3. 특정 미국 거래일 또는 공휴일 수동 테스트
python main.py --date 2026-12-03
python main.py --date 2026-11-26   # 추수감사절 휴장일 리포트 테스트
```
