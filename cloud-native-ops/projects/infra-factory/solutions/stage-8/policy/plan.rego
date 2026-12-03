# Policy as code. Terraform can print what it is ABOUT to do as JSON; these rules read it and refuse a bad plan
# BEFORE anything touches the cluster.
package main

import rego.v1

# Everything the plan will create or update.
changes contains rc if {
	some rc in input.resource_changes
	rc.change.after != null
}

# 1. Every namespace says who owns it and who pays.
deny contains msg if {
	some rc in changes
	rc.type == "kubernetes_namespace_v1"
	some label in ["z2h/owner", "z2h/cost-center"]
	object.get(rc.change.after.metadata[0].labels, label, "") == ""
	msg := sprintf("%s: the namespace has no %q label (who owns it? who pays?)", [rc.address, label])
}

# 2. Never deploy an image called "latest": nobody can say which version is running.
deny contains msg if {
	some rc in changes
	rc.type == "helm_release"
	some s in rc.change.after.set
	s.name == "image.tag"
	s.value == "latest"
	msg := sprintf("%s: the image tag is \"latest\"", [rc.address])
}

# 3. Production runs at least two copies.
deny contains msg if {
	some rc in changes
	rc.type == "helm_release"
	rc.index == "prod"
	some s in rc.change.after.set
	s.name == "replicaCount"
	to_number(s.value) < 2
	msg := sprintf("%s: production must run at least 2 replicas (it has %v)", [rc.address, s.value])
}
