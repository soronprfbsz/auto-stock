# GitLab CI/CD 파이프라인 설계

## 개요

GitLab(gitlab.soronai.com) push 시 자동으로 Docker 이미지 빌드 및 서비스 재시작을 수행하는 CI/CD 파이프라인.

## 환경

- GitLab: `gitlab.soronai.com/me/stock-automation`
- 배포 서버: GitLab과 동일 머신
- GitLab Runner: 서버에 설치 완료 (shell executor)
- 런타임: Docker Compose

## 파이프라인 구조

```
push to any branch → build
push to main       → build → deploy
```

### build 스테이지
- `docker compose build` 실행
- 모든 브랜치에서 실행

### deploy 스테이지
- `docker compose down` → `docker compose up -d`
- `main` 브랜치에서만 실행
- 짧은 다운타임 허용

## 설정 파일

### `.gitlab-ci.yml`
- shell executor 사용 (서버 직접 실행)
- 2개 스테이지: build, deploy
- `.env` 파일은 서버에 직접 관리 (CI 변수로 관리하지 않음)

## 전제 조건

1. GitLab Runner가 `docker`, `docker compose` 명령어 실행 가능
2. Runner 사용자가 docker 그룹에 포함
3. 서버의 프로젝트 디렉토리에 `.env` 파일 존재

## 결정 사항

- Container Registry 미사용 (같은 머신이므로 불필요)
- 테스트 스테이지 없음 (추후 추가 예정)
- main 브랜치만 배포 트리거
