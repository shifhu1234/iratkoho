# Infrastruktúra mint kód (OpenTofu) és Konfigurációmenedzsment (Ansible) – Rétegzési Döntések

Az Iratkohó üzemeltetési rétegeit tudatosan három jól elkülönített felelősségi körre bontottuk, hogy elkerüljük az eszközök közötti átfedést és biztosítsuk a tiszta reprodukálhatóságot:

| Réteg | Eszköz | Felelősségi kör | Miért ez az eszköz? |
| :--- | :--- | :--- | :--- |
| **1. Klaszter alap-infrastruktúra & biztonsági korlátok** | **OpenTofu** (`infra/opentofu/`) | `monitoring` (és opcionálisan `dev`/`prod`) namespace-ek, környezetenkénti `ResourceQuota`, `LimitRange` és adatbázis/Redis `NetworkPolicy` szabályok. | Deklaratív state-alapú erőforrás-kezelés (`plan` / `apply`), tiszta drift-ellenőrzés (`No changes`), felhős Kubernetes (EKS/GKE/AKS) esetén ugyanilyen módon kiterjeszthető VPC/IAM/nodepool réteggel. |
| **2. Lokális bootstrap & konfiguráció-előkészítés** | **Ansible** (`infra/ansible/`) | Pre-flight fájl- és környezetellenőrzés, `.env` és Gitből kizárt, véletlenszerű lokális K8s `Secret` fájlok idempotens generálása (`no_log: true`), könyvtárszerkezet biztosítása. | Procedurális, mégis idempotens (`changed=0` ismételt futtatáskor) konfiguráció-előkészítés. Windows-on is reprodukálható a mellékelt `infra/ansible/Dockerfile` konténerből. |
| **3. Alkalmazás életciklus & GitOps kiadáskezelés** | **Helm + ArgoCD** (`charts/iratkoho/`, `gitops/`) | API, Worker, Web, PostgreSQL, Redis, MinIO, PVC, HPA, verziózás, rollback és folyamatos Git-szinkronizáció (`selfHeal`). | Az alkalmazás-specifikus sablonozás, verziókövetés (`helm rollback`) és automatikus drift-javítás natívan a Helm + ArgoCD erőssége. |

## Megjegyzés a `NetworkPolicy` érvényesítéséről

Az OpenTofu által létrehozott `iratkoho-postgres-allow-app-only` és `iratkoho-redis-allow-app-only` `NetworkPolicy` erőforrások deklaratívan csak az `api` és `worker` podok felől engedélyezik az 5432 és 6379 portok elérését. A lokális `kind` klaszter alapértelmezett `kindnet` CNI pluginje a manifesteket elfogadja és tárolja, míg a tényleges csomagszintű kikényszerítéshez éles klaszterben NetworkPolicy-képes CNI (pl. **Calico** vagy **Cilium**) szükséges.
