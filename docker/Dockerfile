FROM ros:humble-ros-base-jammy
RUN apt-get update && apt-get install -y python3-pip python3-venv python3-dev build-essential && rm -rf /var/lib/apt/lists/*
RUN pip3 install --upgrade pip && pip3 install casadi pyhop numpy
WORKDIR /workspace
CMD ["/bin/bash"]
