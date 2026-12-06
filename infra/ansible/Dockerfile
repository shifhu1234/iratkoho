# syntax=docker/dockerfile:1

FROM python:3.12-slim

ENV PIP_NO_CACHE_DIR=1 \
    ANSIBLE_CONFIG=/repo/infra/ansible/ansible.cfg

RUN pip install --upgrade pip && pip install ansible-core==2.18.1

WORKDIR /repo/infra/ansible

CMD ["ansible-playbook", "-i", "inventory.ini", "site.yml"]
