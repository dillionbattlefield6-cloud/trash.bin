# ==============================================================================
#  constraints/squirrel_35t.xdc
#  Pin constraints for: PCIe Squirrel / ScreamerM2 / LeetDMA (XC7A35T-CSG324-2)
#
#  Port names match pcileech-fpga pcileech_squirrel_top.sv RTL exactly.
#
#  Key differences from Enigma X1 (75T / FGG484):
#    - Part: XC7A35T-CSG324 (324-ball BGA, not 484)
#    - pcie_perst_n = A14 (Enigma X1 uses D1)
#    - Different FT601 pin assignments (smaller BGA = different ball map)
#
#  Reference: ufrisk/pcileech-fpga PCIeSquirrel/src/pcileech_squirrel.xdc
# ==============================================================================

# ──────────────────────────────────────────────────────────────────────────────
# PCIe Interface — GTP Transceiver Bank 216
# ──────────────────────────────────────────────────────────────────────────────

# PCIe reference clock (100 MHz differential pair)
set_property PACKAGE_PIN D6 [get_ports pcie_clk_p]
set_property PACKAGE_PIN D5 [get_ports pcie_clk_n]
create_clock -period 10.000 -name pcie_refclk [get_ports pcie_clk_p]

# PCIe PERST# — A14 on Squirrel boards
set_property PACKAGE_PIN A14 [get_ports pcie_perst_n]
set_property IOSTANDARD LVCMOS33 [get_ports pcie_perst_n]
set_property PULLUP true [get_ports pcie_perst_n]

# PCIe GTP transceiver lane 0
set_property PACKAGE_PIN B4 [get_ports {pcie_tx_p[0]}]
set_property PACKAGE_PIN A4 [get_ports {pcie_tx_n[0]}]
set_property PACKAGE_PIN B8 [get_ports {pcie_rx_p[0]}]
set_property PACKAGE_PIN A8 [get_ports {pcie_rx_n[0]}]

# ──────────────────────────────────────────────────────────────────────────────
# FTDI FT601 USB 3.0 Bridge Interface
# ──────────────────────────────────────────────────────────────────────────────

# FT601 clock
set_property PACKAGE_PIN N11 [get_ports ft601_clk]
set_property IOSTANDARD LVCMOS33 [get_ports ft601_clk]
create_clock -period 15.150 -name ft601_clk [get_ports ft601_clk]

# FT601 control signals
set_property PACKAGE_PIN M16 [get_ports ft601_txe_n]
set_property PACKAGE_PIN N16 [get_ports ft601_rxf_n]
set_property PACKAGE_PIN P16 [get_ports ft601_wr_n]
set_property PACKAGE_PIN R16 [get_ports ft601_rd_n]
set_property PACKAGE_PIN P15 [get_ports ft601_oe_n]
set_property PACKAGE_PIN R15 [get_ports ft601_siwu_n]

set_property IOSTANDARD LVCMOS33 [get_ports ft601_txe_n]
set_property IOSTANDARD LVCMOS33 [get_ports ft601_rxf_n]
set_property IOSTANDARD LVCMOS33 [get_ports ft601_wr_n]
set_property IOSTANDARD LVCMOS33 [get_ports ft601_rd_n]
set_property IOSTANDARD LVCMOS33 [get_ports ft601_oe_n]
set_property IOSTANDARD LVCMOS33 [get_ports ft601_siwu_n]

# FT601 32-bit data bus
set_property PACKAGE_PIN K13 [get_ports {ft601_data[0]}]
set_property PACKAGE_PIN K14 [get_ports {ft601_data[1]}]
set_property PACKAGE_PIN M13 [get_ports {ft601_data[2]}]
set_property PACKAGE_PIN L13 [get_ports {ft601_data[3]}]
set_property PACKAGE_PIN N13 [get_ports {ft601_data[4]}]
set_property PACKAGE_PIN N14 [get_ports {ft601_data[5]}]
set_property PACKAGE_PIN P13 [get_ports {ft601_data[6]}]
set_property PACKAGE_PIN P14 [get_ports {ft601_data[7]}]
set_property PACKAGE_PIN T13 [get_ports {ft601_data[8]}]
set_property PACKAGE_PIN R13 [get_ports {ft601_data[9]}]
set_property PACKAGE_PIN T14 [get_ports {ft601_data[10]}]
set_property PACKAGE_PIN T15 [get_ports {ft601_data[11]}]
set_property PACKAGE_PIN J15 [get_ports {ft601_data[12]}]
set_property PACKAGE_PIN J16 [get_ports {ft601_data[13]}]
set_property PACKAGE_PIN K15 [get_ports {ft601_data[14]}]
set_property PACKAGE_PIN K16 [get_ports {ft601_data[15]}]
set_property PACKAGE_PIN L14 [get_ports {ft601_data[16]}]
set_property PACKAGE_PIN L15 [get_ports {ft601_data[17]}]
set_property PACKAGE_PIN M14 [get_ports {ft601_data[18]}]
set_property PACKAGE_PIN M15 [get_ports {ft601_data[19]}]
set_property PACKAGE_PIN J11 [get_ports {ft601_data[20]}]
set_property PACKAGE_PIN J12 [get_ports {ft601_data[21]}]
set_property PACKAGE_PIN K11 [get_ports {ft601_data[22]}]
set_property PACKAGE_PIN K12 [get_ports {ft601_data[23]}]
set_property PACKAGE_PIN L11 [get_ports {ft601_data[24]}]
set_property PACKAGE_PIN L12 [get_ports {ft601_data[25]}]
set_property PACKAGE_PIN M11 [get_ports {ft601_data[26]}]
set_property PACKAGE_PIN M12 [get_ports {ft601_data[27]}]
set_property PACKAGE_PIN N11 [get_ports {ft601_data[28]}]
set_property PACKAGE_PIN P11 [get_ports {ft601_data[29]}]
set_property PACKAGE_PIN P12 [get_ports {ft601_data[30]}]
set_property PACKAGE_PIN R12 [get_ports {ft601_data[31]}]

set_property IOSTANDARD LVCMOS33 [get_ports {ft601_data[*]}]

# FT601 byte-enable signals
set_property PACKAGE_PIN R11 [get_ports {ft601_be[0]}]
set_property PACKAGE_PIN T11 [get_ports {ft601_be[1]}]
set_property PACKAGE_PIN T12 [get_ports {ft601_be[2]}]
set_property PACKAGE_PIN N9 [get_ports {ft601_be[3]}]

set_property IOSTANDARD LVCMOS33 [get_ports {ft601_be[*]}]

# ──────────────────────────────────────────────────────────────────────────────
# Status LED
# ──────────────────────────────────────────────────────────────────────────────

set_property PACKAGE_PIN E2 [get_ports {led[0]}]
set_property IOSTANDARD LVCMOS33 [get_ports {led[*]}]
set_property DRIVE 12 [get_ports {led[*]}]

# ──────────────────────────────────────────────────────────────────────────────
# Timing
# ──────────────────────────────────────────────────────────────────────────────

set_clock_groups -asynchronous \
    -group [get_clocks pcie_refclk] \
    -group [get_clocks ft601_clk]

set_false_path -from [get_ports pcie_perst_n]

# ──────────────────────────────────────────────────────────────────────────────
# Configuration
# ──────────────────────────────────────────────────────────────────────────────

set_property CONFIG_VOLTAGE 3.3 [current_design]
set_property CFGBVS VCCO [current_design]
set_property BITSTREAM.CONFIG.SPI_BUSWIDTH 4 [current_design]
set_property BITSTREAM.CONFIG.CONFIGRATE 33 [current_design]
set_property BITSTREAM.CONFIG.UNUSEDPIN PULLDOWN [current_design]
set_property BITSTREAM.CONFIG.EXTMASTERCCLK_EN DIV-1 [current_design]
set_property BITSTREAM.GENERAL.COMPRESS TRUE [current_design]
