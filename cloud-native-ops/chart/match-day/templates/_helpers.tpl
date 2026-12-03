{{- define "match.fullname" -}}{{ .Release.Name }}{{- end -}}
{{- define "match.selectorLabels" -}}
app.kubernetes.io/name: match-day
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}
{{- define "match.labels" -}}
{{ include "match.selectorLabels" . }}
app.kubernetes.io/version: {{ .Values.image.tag | default .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- if .Values.slot }}
slot: {{ .Values.slot }}
{{- end }}
{{- with .Values.commonLabels }}
{{ toYaml . }}
{{- end }}
{{- end -}}
