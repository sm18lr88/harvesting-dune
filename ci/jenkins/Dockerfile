# The Jenkins controller for harvesting-dune. Builds run on the Windows agent (ci/jenkins/agent.ps1),
# because the installer needs Windows; this container only schedules them and keeps the history.
FROM jenkins/jenkins:lts-jdk21
RUN jenkins-plugin-cli --plugins \
    configuration-as-code \
    job-dsl \
    workflow-aggregator \
    git \
    credentials-binding \
    timestamper \
    pipeline-stage-view
