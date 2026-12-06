# Helyreállítási Eljárások és Kipróbált Incidenspróbák (Recovery Drills)

Az Iratkohó négy szinten biztosít hibatűrést és helyreállítást. Az alábbi eljárások mindegyike valós futtatással lett kipróbálva és bizonyítékkal archiválva a `docs/evidence/` könyvtárban.

---

## 1. Kubernetes Worker Pod-Crash Helyreállítási Próba (`iratkoho-prod`)

**Forgatókönyv:** Éles (`iratkoho-prod`) környezetben egy aktív Worker pod váratlan, azonnali leállása (`--grace-period=0 --force`).

### Eljárás lépései
1. Alapállapot ellenőrzése (`kubectl get pods -n iratkoho-prod` – 2/2 worker pod `Running`).
2. Hibainjektálás:
   ```powershell
   kubectl delete pod <worker-pod-name> -n iratkoho-prod --grace-period=0 --force
   ```
3. Megfigyelés:
   - A 2. worker pod (`iratkoho-prod-iratkoho-worker-5df4ddc88f-lcfkm`) megszakítás nélkül tovább szolgálja a Redis sort.
   - A Kubernetes ReplicaSet azonnal elindítja a pótló podot (`ddxjr`), amely **12 másodperc alatt** `1/1 Running (Ready)` állapotba kerül.
   - Ha a kiesett pod éppen feldolgozott egy jobot, annak Redis heartbeat kulcsa (`iratkoho:job:heartbeat:{job_id}`) lejár, és a többi workerben futó **Stuck-Job Reaper** automatikusan visszateszi a feladatot a `pending` sorba.
   - Mindhárom PersistentVolumeClaim (`postgres`, `redis`, `minio`) végig `Bound` állapotban marad → **nulla adatvesztés**.

**Bizonyíték:** [`docs/evidence/recovery-drill.txt`](evidence/recovery-drill.txt)

---

## 2. Alkalmazásszintű Hiba → Dead-Letter Queue → Kézi Helyreállítás (`/retry`)

**Forgatókönyv:** Hibára futó feladat (pl. `simulate_failure=True` vagy átmeneti feldolgozási hiba) kezelése adatvesztés nélkül.

### Eljárás lépései
1. Hibás feladat beküldése (`POST /api/v1/jobs/pdf`, `simulate_failure: true`).
2. A Worker 3 alkalommal exponenciális backoff-fal újrapróbálja (`0.5s`, `1.0s`), minden próbálkozást rögzítve a `job_events` táblában (`JOB_RETRY_SCHEDULED`).
3. A 3. sikertelen próbálkozás után a feladat `DEAD_LETTER` állapotba és az `iratkoho:jobs:dlq` sorba kerül (`JOB_DEAD_LETTER`).
4. Üzemeltetői/felhasználói helyreállítás a Web UI `Újrapróbálás` gombjával vagy API-n:
   ```powershell
   Invoke-RestMethod -Method Post -Uri "http://localhost:8080/api/v1/jobs/<job_id>/retry"
   ```
5. A feladat visszakerül `PENDING` állapotba (`JOB_MANUAL_RETRY`), a Worker feldolgozza (`DONE`), és a kész `%PDF-` letölthető.

**Bizonyíték:** [`docs/evidence/pytest-report.txt`](evidence/pytest-report.txt) (`test_journey_3_failure_dlq_and_recovery PASSED`)

---

## 3. Hibás Kiadás Visszaállítása (`helm rollback`)

**Forgatókönyv:** Nem létező vagy hibás konténerkép tag kiadása (`ErrImagePull`).

### Eljárás lépései
1. Hibás kiadás (Revision 3: `api.image.tag=nonexistent-broken-tag`) → RollingUpdate miatt a régi pod tovább fut (nulla leállás), az új pod `ErrImagePull`.
2. Visszaállítás az utolsó ismert jó verzióra (Revision 2 – `v1.1.0`):
   ```powershell
   helm rollback iratkoho-dev 2 -n iratkoho-dev --wait --timeout 2m
   ```
3. `helm history iratkoho-dev -n iratkoho-dev` igazolja a Revision 4 (`Rollback to 2`) sikeres állapotát.

**Bizonyíték:** [`docs/evidence/helm-rollback.txt`](evidence/helm-rollback.txt)

---

## 4. Konfigurációs Drift Automatikus Helyreállítása (ArgoCD `selfHeal`)

**Forgatókönyv:** Manuális, nem verziókezelt beavatkozás a klaszteren (`kubectl scale --replicas=3` + `kubectl delete service`).

### Eredmény
- Az ArgoCD `iratkoho-dev` (`selfHeal: true`, `prune: true`) másodperceken belül észlelte az eltérést, visszaskálázta a `web` Deploymentet `1/1`-re és újralétrehozta a törölt Service-t.

**Bizonyíték:** [`docs/evidence/gitops-sync.txt`](evidence/gitops-sync.txt)
