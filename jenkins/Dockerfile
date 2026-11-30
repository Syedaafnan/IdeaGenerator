# Jenkins controller for local delivery to the kind cluster.
# Tools needed by the Jenkinsfile: git (in the base image), docker CLI, kind, kubectl.
FROM docker:27.4.1-cli AS dockercli

FROM jenkins/jenkins:2.479.3-lts-jdk17
USER root
ARG KIND_VERSION=v0.26.0
ARG KUBECTL_VERSION=v1.31.4
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
RUN curl -fsSLo /usr/local/bin/kind "https://kind.sigs.k8s.io/dl/${KIND_VERSION}/kind-linux-amd64" \
 && curl -fsSLo /usr/local/bin/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
 && chmod 0755 /usr/local/bin/kind /usr/local/bin/kubectl
USER jenkins
COPY --chown=jenkins:jenkins plugins.txt /usr/share/jenkins/ref/plugins.txt
RUN jenkins-plugin-cli --plugin-file /usr/share/jenkins/ref/plugins.txt
COPY --chown=jenkins:jenkins casc.yaml /var/jenkins_home/casc.yaml
ENV CASC_JENKINS_CONFIG=/var/jenkins_home/casc.yaml \
    JAVA_OPTS="-Djenkins.install.runSetupWizard=false -Xmx768m"
