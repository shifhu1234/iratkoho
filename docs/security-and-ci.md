# CI Pipeline, Artifact-kezelés és DevSecOps Biztonsági Elvek

## 1. GitHub Actions CI munkafolyamat (`.github/workflows/ci.yml`)

A pipeline minden `main` ágra érkező `push`, `v*` verzió-tag, illetve `pull_request` esetén automatikusan lefut az alábbi sorrendben:

1. **`secret-scan` (Gitleaks):**
   - A teljes Git előzményt (`fetch-depth: 0`) átvizsgálja titkok, API-kulcsok és privát kulcsok után.
   - Fail-fast kapuként blokkolja a pipeline-t, ha bármilyen valódi hozzáférési adat kerülne a repóba.
2. **`lint-and-unit` (Ruff + pytest):**
   - Python 3.12 környezetben futtatja a `ruff check` statikus kódelemzőt, majd az izolált unit és FastAPI integrációs teszteket.
   - JUnit XML tesztriportot tölt fel GitHub Actions artifactként.
3. **`e2e-test` (Docker Compose + 3 felhasználói folyamat):**
   - Tiszta runnerben felhúzza a teljes `docker compose` stacket (`postgres`, `redis`, `minio`, `api`, `worker`, `web`).
   - A konténerizált `iratkoho-test:ci` runnerből az Nginx reverse proxy-n (`http://web:8080`) keresztül igazolja mind a 3 dokumentált felhasználói folyamatot (PDF generálás, képoptimalizálás + vízjel, hiba → `DEAD_LETTER` → `/retry` → `DONE` helyreállítás).
4. **`build-scan-sign` (Matrix: `api`, `worker`, `web`):**
   - **Artifact-kezelés:** `main` ágon és `v*` tag-eknél szemantikus + commit SHA (`sha-...`) tagekkel pusholja a konténerképeket a **GitHub Container Registry-be (`ghcr.io`)**. PR-eknél csak lokális build és vizsgálat történik.
   - **Sebezhetőségvizsgálat (Trivy):** `HIGH` és `CRITICAL` sérülékenységek ellenőrzése (`--ignore-unfixed`), riport mentése artifactként.
   - **SBOM (Syft):** Minden image-hez gépileg feldolgozható **SPDX JSON** Software Bill of Materials készül és artifactként archiválódik.
   - **Digitális aláírás (Cosign):** Sigstore OIDC **keyless** aláírás (`id-token: write`) és azonnali `cosign verify` ellenőrzés a `ghcr.io` image digestre.

## 2. Titokkezelési elvek (Secret Hygiene)

- **Nulla titok a Gitben:** A `.gitignore` kizárja a `.env`, `.env.*`, `*.pem`, `*.key`, `*secret*.yaml`, `*.tfvars`, `*.tfstate` fájlokat.
- **Környezeti sablon:** Kizárólag a `.env.example` van verziókezelve, egyértelmű `CHANGE_ME_...` placeholder értékekkel.
- **Kötelező injektálás:** A `docker-compose.yml` `${VAR:?message}` szintaxissal megakadályozza az üres jelszóval való indulást, a Kubernetes/Helm kiadásnál pedig külső `Secret` / `--set` injektálás történik.
- **Nem-root futtatás:** Mindhárom alkalmazáskonténer (`api`, `worker`, `web`) dedikált non-root felhasználóval fut (`10001:10001` ill. `nginx-unprivileged`).

## 3. Lokális futtatás

```powershell
.\scripts\security-check.ps1
```

A script Docker konténerekből (külső binárisok telepítése nélkül) futtatja a Gitleaks, Trivy és Syft vizsgálatokat, és az eredményeket a `docs/evidence/` könyvtárba menti.
