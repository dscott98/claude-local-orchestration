#!/bin/bash

# Initialize Claude Local Orchestration System

set -e

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${BLUE}                    Claude Local Orchestration System                             ${NC}"
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""

# Step 1: Check prerequisites
echo -e "${YELLOW}📋 Checking prerequisites...${NC}"

# Check Docker
if ! command -v docker &> /dev/null; then
    echo -e "${RED}❌ Docker not found! Please install Docker first.${NC}"
    exit 1
fi
echo -e "${GREEN}  ✓ Docker installed${NC}"

# Check Docker Compose
if ! command -v docker-compose &> /dev/null; then
    echo -e "${RED}❌ Docker Compose not found! Please install Docker Compose first.${NC}"
    exit 1
fi
echo -e "${GREEN}  ✓ Docker Compose installed${NC}"

# Check Claude CLI
if ! command -v claude &> /dev/null; then
    echo -e "${RED}❌ Claude CLI not found!${NC}"
    echo -e "${YELLOW}  Installing Claude CLI...${NC}"
    npm install -g claude-code
    
    if ! command -v claude &> /dev/null; then
        echo -e "${RED}  Failed to install Claude CLI. Please install manually:${NC}"
        echo "    npm install -g claude-code"
        exit 1
    fi
fi
echo -e "${GREEN}  ✓ Claude CLI installed${NC}"

# Check Python
if ! command -v python3 &> /dev/null; then
    echo -e "${RED}❌ Python 3 not found! Please install Python 3.8+${NC}"
    exit 1
fi
echo -e "${GREEN}  ✓ Python 3 installed${NC}"

# Step 2: Check Claude authentication
echo ""
echo -e "${YELLOW}🔐 Checking Claude authentication...${NC}"
if claude --version &> /dev/null; then
    echo -e "${GREEN}  ✓ Claude CLI is accessible${NC}"
else
    echo -e "${YELLOW}  ⚠️  Claude CLI may not be authenticated${NC}"
    echo -e "${YELLOW}  Run 'claude login' if you haven't already${NC}"
fi

# Step 3: Check and install Python dependencies
echo ""
echo -e "${YELLOW}📦 Checking Python dependencies...${NC}"

# Function to check if a Python package is installed
check_python_package() {
    python3 -c "import $1" 2>/dev/null
}

# Check for required packages
MISSING_PACKAGES=""
if ! check_python_package "httpx"; then
    MISSING_PACKAGES="$MISSING_PACKAGES httpx"
fi
if ! check_python_package "psutil"; then
    MISSING_PACKAGES="$MISSING_PACKAGES psutil"
fi

if [ -n "$MISSING_PACKAGES" ]; then
    echo -e "${YELLOW}  Missing packages:$MISSING_PACKAGES${NC}"
    echo -e "${YELLOW}  Attempting to install...${NC}"
    
    # Try pip with --user flag first
    if pip3 install --user $MISSING_PACKAGES 2>/dev/null; then
        echo -e "${GREEN}  ✓ Python dependencies installed${NC}"
    else
        # Check if this is an externally managed environment
        echo -e "${YELLOW}  Standard pip install failed. Checking environment...${NC}"
        
        # For Ubuntu/Debian systems with python3-* packages
        if command -v apt &> /dev/null; then
            echo -e "${YELLOW}  Debian/Ubuntu system detected${NC}"
            echo -e "${RED}  Please install Python packages using:${NC}"
            echo "    sudo apt install python3-httpx python3-psutil"
            echo ""
            echo -e "${YELLOW}  Alternative options:${NC}"
            echo "  1. Create a virtual environment:"
            echo "     python3 -m venv venv"
            echo "     source venv/bin/activate"
            echo "     pip install httpx psutil"
            echo ""
            echo "  2. Use pipx (if installed):"
            echo "     pipx install httpx psutil"
            echo ""
            echo "  3. Force pip (not recommended):"
            echo "     pip3 install --break-system-packages httpx psutil"
            exit 1
        else
            echo -e "${RED}  Failed to install Python dependencies${NC}"
            echo "  Please install manually: pip3 install $MISSING_PACKAGES"
            exit 1
        fi
    fi
else
    echo -e "${GREEN}  ✓ All Python dependencies already installed${NC}"
fi

# Step 4: Create directories
echo ""
echo -e "${YELLOW}📁 Creating directories...${NC}"
mkdir -p shared/workspace
mkdir -p logs
echo -e "${GREEN}  ✓ Directories created${NC}"

# Step 5: Build and start orchestration services
echo ""
echo -e "${YELLOW}🔨 Building Docker images...${NC}"
docker-compose build
echo -e "${GREEN}  ✓ Docker images built${NC}"

echo ""
echo -e "${YELLOW}🚀 Starting orchestration services...${NC}"
docker-compose up -d
echo -e "${GREEN}  ✓ Services started${NC}"

# Step 6: Wait for services to be ready
echo ""
echo -e "${YELLOW}⏳ Waiting for services to initialize...${NC}"
sleep 5

# Check service health
echo ""
echo -e "${YELLOW}🏥 Verifying service health...${NC}"

# Check Orchestrator
if curl -s http://localhost:8000 > /dev/null 2>&1; then
    echo -e "${GREEN}  ✓ Orchestrator API is running${NC}"
else
    echo -e "${RED}  ✗ Orchestrator API not accessible${NC}"
fi

# Check Redis Commander
if curl -s http://localhost:8081 > /dev/null 2>&1; then
    echo -e "${GREEN}  ✓ Redis Commander is running${NC}"
else
    echo -e "${YELLOW}  ⚠️  Redis Commander may still be starting${NC}"
fi

# Make scripts executable
chmod +x scripts/*.sh

echo ""
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${GREEN}                     ✨ System Initialized Successfully! ✨                       ${NC}"
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""
echo -e "${GREEN}📊 Service URLs:${NC}"
echo -e "  • Orchestrator API:  ${BLUE}http://localhost:8000${NC}"
echo -e "  • API Documentation: ${BLUE}http://localhost:8000/docs${NC}"
echo -e "  • Redis Commander:   ${BLUE}http://localhost:8081${NC}"
echo ""
echo -e "${GREEN}🚀 Next Steps:${NC}"
echo -e "  1. Launch workers:   ${YELLOW}./scripts/launch_workers.sh${NC}"
echo -e "  2. Submit tasks via API or test script"
echo -e "  3. Monitor progress in Redis Commander"
echo ""
echo -e "${GREEN}📝 Quick Test:${NC}"
echo -e "  ${YELLOW}curl http://localhost:8000/workers/status${NC}"
echo ""
echo -e "${GREEN}🛑 To stop everything:${NC}"
echo -e "  ${YELLOW}./scripts/stop_workers.sh${NC}"
echo -e "  ${YELLOW}docker-compose down${NC}"
echo ""