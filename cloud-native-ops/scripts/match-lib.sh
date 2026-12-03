# Shared by both cloud-native projects (infra-factory, production-ready). Source it AFTER cicd-observability/scripts/k8s-lib.sh.
# The IPL Match Day app is its own thing here: its own source (cloud-native-ops/app), chart (cloud-native-ops/chart/match-day)
# and image (match-day). The CI/CD projects keep their own app, untouched.
export MATCH_IMAGE_TAG=${MATCH_IMAGE_TAG:-2.0.0}        # one tag, everywhere: the Terraform default and the image build must agree
