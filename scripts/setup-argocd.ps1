#Requires -Version 5.1
$ErrorActionPreference = "Continue"

Write-Host "=== Installing ArgoCD into 'argocd' namespace ==="
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply --server-side --force-conflicts -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml

Write-Host "=== Waiting for ArgoCD core deployments to become available ==="
kubectl wait --for=condition=Available deployment/argocd-server -n argocd --timeout=240s
kubectl wait --for=condition=Available deployment/argocd-repo-server -n argocd --timeout=240s
kubectl wait --for=condition=Available deployment/argocd-applicationset-controller -n argocd --timeout=240s

Write-Host "=== Applying Iratkoho ArgoCD Applications ==="
kubectl apply -f gitops/apps/iratkoho-dev-app.yaml
kubectl apply -f gitops/apps/iratkoho-prod-app.yaml

kubectl get applications.argoproj.io -n argocd
Write-Host "ArgoCD UI elérhető: kubectl port-forward svc/argocd-server -n argocd 8443:443"
