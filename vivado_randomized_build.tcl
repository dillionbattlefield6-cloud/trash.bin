# vivado_randomized_build.tcl
# Usage:
#   vivado -mode batch -source vivado_randomized_build.tcl -tclargs <name> <part> <top> <src_dir> <xdc> <out_dir> <directive>

set project_name [lindex $argv 0]
if {$project_name eq ""} { set project_name "pcileech_polymorphic" }

set part [lindex $argv 1]
if {$part eq ""} { set part "xc7a75tfgg484-2" }

set top [lindex $argv 2]
if {$top eq ""} { set top "pcileech_enigma_x1_top" }

set src_dir [lindex $argv 3]
if {$src_dir eq ""} { set src_dir "./src" }

set xdc_file [lindex $argv 4]
if {$xdc_file eq ""} {
  # Auto-select board XDC based on the part
  if {[string match "*35t*" $part]} {
    set xdc_file "./constraints/squirrel_35t.xdc"
  } else {
    set xdc_file "./constraints/enigma_x1.xdc"
  }
}

set out_dir [lindex $argv 5]
if {$out_dir eq ""} { set out_dir "./output" }

set directive [lindex $argv 6]
if {$directive eq ""} { set directive "Explore" }

set build_dir "./build_vivado"
create_project -force $project_name $build_dir -part $part

# Add RTL sources from the src directory
set src_files [glob -nocomplain $src_dir/*.v $src_dir/*.sv $src_dir/*.vh]
if {[llength $src_files] == 0} {
  puts "ERROR: No RTL source files found in $src_dir"
  puts "       You need pcileech-fpga RTL sources in this directory."
  puts "       Clone https://github.com/ufrisk/pcileech-fpga and copy"
  puts "       the relevant .sv/.v/.vh files to $src_dir"
  exit 1
}
add_files -fileset sources_1 $src_files

# Also include config.vh from the output directory if it exists
if {[file exists "${out_dir}/config.vh"]} {
  add_files -fileset sources_1 "${out_dir}/config.vh"
  puts "Including config.vh from ${out_dir}"
}

if {[file exists $xdc_file]} {
  add_files -fileset constrs_1 $xdc_file
} else {
  puts "WARNING: Constraints file not found: $xdc_file"
  puts "         Build may fail at implementation without timing constraints."
}

update_compile_order -fileset sources_1
set_property top $top [current_fileset]

# Check synthesis succeeded before proceeding
launch_runs synth_1
wait_on_run synth_1
if {[get_property STATUS [get_runs synth_1]] != "synth_design Complete!"} {
  puts "ERROR: Synthesis failed. Check logs in $build_dir"
  exit 1
}

set_property strategy Performance_Explore [get_runs impl_1]
set_property STEPS.PLACE_DESIGN.ARGS.DIRECTIVE $directive [get_runs impl_1]
set_property STEPS.ROUTE_DESIGN.ARGS.DIRECTIVE $directive [get_runs impl_1]

launch_runs impl_1 -to_step write_bitstream
wait_on_run impl_1
if {[get_property STATUS [get_runs impl_1]] != "write_bitstream Complete!"} {
  puts "ERROR: Implementation/bitstream generation failed. Check logs in $build_dir"
  exit 1
}

file mkdir $out_dir
write_cfgmem -format bin -loadbit "up 0x0 ${build_dir}/${project_name}.runs/impl_1/${top}.bit" \
  -file "${out_dir}/firmware.bin" -size 128 -interface SPIx4 -force

puts "Bitstream generation complete."

bruh3 generates:
  firmware_75t.bin  → flash image with DNA lock + PCIe params + TLP config
  config.vh         → Verilog defines for VID/DID/class/BAR/MPS/DNA

pcileech-fpga provides:
  pcileech_enigma_x1_top.sv  → top-level RTL
  pcileech_pcie_cfg_a7.sv    → config-space responder (uses config.vh)
  pcileech_tlps128_*.sv      → TLP engine (DMA read/write/completion)
  pcie_7x_0                  → Xilinx PCIe IP core (GTP, LTSSM)

Vivado synthesizes both → final firmware.bit → write_cfgmem → firmware.bin

Reader PC (2nd PC) runs pcileech/MemProcFS
    ↓  LeechCore opens FT601 USB device
    ↓  FT601 on the DMA card (pins Y18 clk, U20/U22/T20/T22 control)
    ↓  Communicates with pcileech-fpga TLP engine
    ↓  LeechCore sends DMA read/write commands over USB
    ↓  pcileech-fpga converts to PCIe TLPs (MemRd/MemWr)
    ↓  Main PC's IOMMU/Root Complex services the TLPs
    ↓  Completion TLPs return to the FPGA
    ↓  FT601 sends data back to LeechCore

Host BIOS/OS enumerates the PCIe bus
    ↓  Sends Config Read TLP to BDF assigned by the RC
    ↓  pcileech-fpga RTL (pcileech_pcie_cfg_a7.sv) responds:
    ↓    VID/DID from config.vh defines or shadow COE
    ↓    Class Code, BAR0 size mask, capability chain
    ↓  Host loads the matching driver (or generic bus driver)
    ↓  Writes Bus Master Enable to Command register
    ↓  DMA is now possible

firmware_75t.bin (16 MB, SPIx4 bit-swapped)
    ↓  OpenOCD / JTAG writes to onboard SPI NOR flash
    ↓  On power-up, FPGA reads SPI flash via CCLK
    ↓  Bit-swap is undone by SPIx4 hardware
    ↓  Configuration engine finds sync word (0xAA995566)
    ↓  Processes Type-1/Type-2 packets sequentially
    ↓  Writes IDCODE, COR0, CTL0 registers
    ↓  Loads frame data into the configuration fabric
    ↓  DESYNC releases the configuration engine
    ↓  FPGA is now running the loaded design

FPGA boots → GTP transceiver initializes on Bank 216
    ↓  pcie_perst_n (pin D1) goes HIGH when motherboard deasserts PERST#
    ↓  100 MHz refclk on F6/E6 drives the PLL
    ↓  GTP lane 0 (B6/A6 TX, B10/A10 RX) starts LTSSM
    ↓  Link trains to Gen2 x1 (5.0 GT/s)
    ↓  LED[1] (H1) goes green
