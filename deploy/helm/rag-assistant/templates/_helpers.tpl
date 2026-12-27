{{- define "rag.name" -}}
{{- .Release.Name | trunc 40 | trimSuffix "-" -}}
{{- end }}

{{/* Call with (dict "root" . "component" "api"). */}}
{{- define "rag.selector" -}}
app.kubernetes.io/name: rag-assistant
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- define "rag.labels" -}}
{{ include "rag.selector" . }}
app.kubernetes.io/version: {{ .root.Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
helm.sh/chart: {{ .root.Chart.Name }}-{{ .root.Chart.Version }}
{{- end }}

{{- define "rag.image" -}}
{{- if .Values.image.digest -}}
{{ .Values.image.repository }}@{{ .Values.image.digest }}
{{- else -}}
{{ .Values.image.repository }}:{{ .Values.image.tag }}
{{- end }}
{{- end }}

{{- define "rag.podSecurity" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
fsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end }}

{{- define "rag.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: [ALL]
{{- end }}

{{/* What every container of the app image has in common. */}}
{{- define "rag.container" -}}
image: {{ include "rag.image" . | quote }}
imagePullPolicy: {{ .Values.image.pullPolicy }}
securityContext:
  {{- include "rag.containerSecurity" . | nindent 2 }}
envFrom:
  - configMapRef:
      name: {{ include "rag.name" . }}
env:
  - name: DATABASE_URL
    valueFrom:
      secretKeyRef:
        name: {{ .Values.existingSecret }}
        key: DATABASE_URL
{{- end }}

{{- define "rag.volumeMounts" -}}
- name: tmp
  mountPath: /tmp
{{- if .Values.storage.enabled }}
- name: storage
  mountPath: {{ .Values.storage.mountPath }}
{{- end }}
{{- end }}

{{- define "rag.volumes" -}}
- name: tmp
  emptyDir:
    sizeLimit: 256Mi
{{- if .Values.storage.enabled }}
- name: storage
  persistentVolumeClaim:
    claimName: {{ include "rag.name" . }}-storage
{{- end }}
{{- end }}

{{/* Holds the pod back until the migration Job has finished. */}}
{{- define "rag.waitForMigrations" -}}
- name: wait-for-migrations
  {{- include "rag.container" . | nindent 2 }}
  command:
    - sh
    - -c
    - |
      until alembic current --check-heads >/dev/null 2>&1; do
        echo "Waiting for the database to be at the latest migration"
        sleep 2
      done
  resources:
    {{- toYaml .Values.migrations.resources | nindent 4 }}
  volumeMounts:
    - name: tmp
      mountPath: /tmp
{{- end }}
