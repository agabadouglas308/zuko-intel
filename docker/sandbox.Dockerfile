FROM python:3.12-slim

# Install system dependencies
RUN apt-get update && apt-get install -y \
    bash \
    curl \
    git \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN useradd -m -s /bin/bash sandbox

# Set working directory
WORKDIR /home/sandbox

# Default command
CMD ["/bin/bash"]
