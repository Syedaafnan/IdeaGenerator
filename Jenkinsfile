// Delivery pipeline: runs on the Jenkins container that can reach Docker and the kind cluster.
// A GitHub webhook cannot reach a laptop, so Jenkins polls the repository every 2 minutes.
// Required on the agent: git, docker, kind, kubectl (Kustomize is built into kubectl).
// The kubeconfig is a Jenkins "Secret file" credential, never part of the repository.

def withKube(Closure body) {
    withCredentials([file(credentialsId: env.KUBECONFIG_CREDENTIAL_ID, variable: 'KUBECONFIG')]) {
        body()
    }
}

pipeline {
    agent any

    triggers {
        pollSCM('H/2 * * * *')
    }

    options {
        skipDefaultCheckout(true)
        disableConcurrentBuilds()
        timestamps()
        timeout(time: 30, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20'))
    }

    environment {
        NAMESPACE = 'idea-validator'
        KIND_CLUSTER = 'idea'
        KUBE_CONTEXT = 'kind-idea'
        IMAGE_PREFIX = 'idea'
        KUBECONFIG_CREDENTIAL_ID = 'kind-idea-kubeconfig'
        ROLLOUT_TIMEOUT = '180s'
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                script {
                    env.TAG = sh(script: 'git rev-parse --short=7 HEAD', returnStdout: true).trim()
                    env.DEPLOY_STARTED = 'false'
                }
                echo "Building commit ${env.TAG}"
            }
        }

        stage('Build images') {
            steps {
                sh '''
                    set -eu
                    mkdir -p .build
                    : > .build/images.txt
                    for dockerfile in services/*/Dockerfile; do
                        [ -f "$dockerfile" ] || continue
                        dir=$(dirname "$dockerfile")
                        name=$(basename "$dir")
                        docker build -f "$dockerfile" -t "$IMAGE_PREFIX/$name:$TAG" .
                        echo "$name" >> .build/images.txt
                    done
                    if [ ! -s .build/images.txt ]; then
                        echo "No services with a Dockerfile found, nothing to deploy." >&2
                        exit 1
                    fi
                '''
            }
        }

        stage('Load into kind') {
            steps {
                sh '''
                    set -eu
                    while read -r name; do
                        kind load docker-image "$IMAGE_PREFIX/$name:$TAG" --name "$KIND_CLUSTER"
                    done < .build/images.txt
                '''
            }
        }

        stage('Deploy') {
            steps {
                script {
                    withKube {
                        // From here on a failure triggers the automatic rollback.
                        env.DEPLOY_STARTED = 'true'
                        sh '''
                            set -eu
                            # Overlay that pins every built image to this commit tag.
                            mkdir -p .build/overlay
                            {
                                echo "apiVersion: kustomize.config.k8s.io/v1beta1"
                                echo "kind: Kustomization"
                                echo "resources:"
                                echo "  - ../../k8s/base"
                                echo "images:"
                                while read -r name; do
                                    echo "  - name: $IMAGE_PREFIX/$name"
                                    echo "    newTag: \\"$TAG\\""
                                done < .build/images.txt
                            } > .build/overlay/kustomization.yaml
                            kubectl --context "$KUBE_CONTEXT" apply -k .build/overlay
                        '''
                    }
                }
            }
        }

        stage('Verify rollout') {
            steps {
                script {
                    withKube {
                        sh '''
                            set -eu
                            for deploy in $(kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get deploy -o name); do
                                kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status "$deploy" --timeout="$ROLLOUT_TIMEOUT"
                            done
                        '''
                    }
                }
            }
        }
    }

    post {
        failure {
            script {
                if (env.DEPLOY_STARTED == 'true') {
                    echo 'Deployment failed: rolling every deployment back to its previous revision.'
                    withKube {
                        sh '''
                            for deploy in $(kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get deploy -o name); do
                                # A deployment on its first revision has nothing to undo, so keep going.
                                kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout undo "$deploy" || true
                            done
                            for deploy in $(kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get deploy -o name); do
                                kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status "$deploy" --timeout="$ROLLOUT_TIMEOUT" || true
                            done
                        '''
                    }
                } else {
                    echo 'Failure happened before any deployment, nothing to roll back.'
                }
            }
        }
        success {
            echo "Deployed ${env.TAG} to ${env.KUBE_CONTEXT}/${env.NAMESPACE}."
        }
    }
}
