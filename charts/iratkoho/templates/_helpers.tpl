{{- define "iratkoho.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "iratkoho.fullname" -}}
{{- printf "%s-%s" .Release.Name (include "iratkoho.name" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "iratkoho.labels" -}}
app.kubernetes.io/name: {{ include "iratkoho.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: iratkoho
environment: {{ .Values.environment }}
{{- end -}}

{{- define "iratkoho.secretName" -}}
{{- if .Values.secrets.existingSecret -}}
{{ .Values.secrets.existingSecret }}
{{- else -}}
{{ include "iratkoho.fullname" . }}-secrets
{{- end -}}
{{- end -}}
