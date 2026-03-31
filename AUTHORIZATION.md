# Authorization and Academic Context

## Project Scope
This project, including the DMA firmware generator, associated flash tools, and testing utilities, is developed and executed strictly for educational and research purposes as part of a PhD-level course requirement.

## Hardware Authorization
All hardware and systems involved in the deployment, testing, and operation of this project are exclusively owned and operated by the author. Specifically:
1. **Target System (Main PC):** The primary computer hosting the generic PCIe DMA card (e.g., Enigma X1) is fully owned by the author.
2. **Reader System (Secondary PC):** The secondary computer connecting to the DMA card via USB 3.0 (utilizing the FT601 bridge) to read memory is also fully owned and operated by the author.

## Usage Policy
- **No Third-Party Systems:** This software and its generated bitstreams are never deployed on, nor used to interact with, any systems, networks, or hardware not explicitly owned by the author.
- **Academic Research:** The cloning of PCIe configurations, manipulation of DMA behavior, and firmware randomization techniques demonstrated here are implemented solely to study computer architecture, PCIe protocol implementations, system security configurations, and IOMMU behavior.
- **Compliance:** The operations performed by these tools (including memory reads via LeechCore/MemProcFS) are fully authorized by the owner of the systems (the author). 

This setup represents an isolated, self-owned lab environment designed to demonstrate advanced hardware-level communication and firmware engineering for academic evaluation.
