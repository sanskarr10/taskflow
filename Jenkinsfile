pipeline {
  agent any

  environment {
    REGISTRY = 'ghcr.io/YOUR_GITHUB_USER'
    TAG      = "${env.GIT_COMMIT?.take(7) ?: 'local'}"
  }

  options {
    timestamps()
    disableConcurrentBuilds()
  }

  stages {
    stage('Test') {
      parallel {
        stage('Backend') {
          steps {
            dir('backend') {
              sh '''
                python3 -m venv .venv
                . .venv/bin/activate
                pip install -r requirements-dev.txt
                ruff check .
                pytest -q --cov=app --cov-fail-under=85
              '''
            }
          }
        }
        stage('Frontend') {
          steps {
            dir('frontend') {
              sh 'npm install && npm test'
            }
          }
        }
      }
    }

    stage('Build images') {
      steps {
        sh 'docker build -t $REGISTRY/taskflow-backend:$TAG backend'
        sh 'docker build -t $REGISTRY/taskflow-frontend:$TAG frontend'
      }
    }

    stage('Push images') {
      when { branch 'main' }
      steps {
        withCredentials([usernamePassword(credentialsId: 'ghcr-credentials',
                                          usernameVariable: 'REG_USER',
                                          passwordVariable: 'REG_PASS')]) {
          sh '''
            echo "$REG_PASS" | docker login ghcr.io -u "$REG_USER" --password-stdin
            docker push $REGISTRY/taskflow-backend:$TAG
            docker push $REGISTRY/taskflow-frontend:$TAG
          '''
        }
      }
    }

    stage('Deploy to Kubernetes') {
      when { branch 'main' }
      steps {
        withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
          sh '''
            sed -i "s|ghcr.io/YOUR_GITHUB_USER/taskflow-backend:latest|$REGISTRY/taskflow-backend:$TAG|" k8s/20-backend.yaml
            sed -i "s|ghcr.io/YOUR_GITHUB_USER/taskflow-frontend:latest|$REGISTRY/taskflow-frontend:$TAG|" k8s/30-frontend-ingress.yaml
            kubectl apply -f k8s/
            kubectl -n taskflow rollout status deployment/backend --timeout=180s
            kubectl -n taskflow rollout status deployment/frontend --timeout=180s
          '''
        }
      }
    }
  }

  post {
    failure { echo 'Pipeline failed' }
    always  { cleanWs() }
  }
}
