# vivado_generate_project.tcl
# Usage:
#   vivado -mode tcl -source vivado_generate_project.tcl -tclargs <proj_dir> <part> <top>

set proj_dir [lindex $argv 0]
if {$proj_dir eq ""} { set proj_dir "./vivado" }

set part [lindex $argv 1]
if {$part eq ""} { set part "xc7a75tfgg484-2" }

set top [lindex $argv 2]
if {$top eq ""} { set top "pcileech_enigma_x1_top" }

create_project -force bruh3_dma $proj_dir -part $part

# Add RTL sources (update paths as needed)
if {[file exists "./rtl"]} {
  set rtl_files [glob -nocomplain ./rtl/*.v ./rtl/*.sv ./rtl/*.vh]
  if {[llength $rtl_files] > 0} {
    add_files -fileset sources_1 $rtl_files
  } else {
    puts "WARNING: rtl/ directory exists but contains no .v/.sv/.vh files."
  }
} else {
  puts "WARNING: rtl/ directory not found."
  puts "         Clone pcileech-fpga and copy RTL sources to rtl/ before building."
}

# Include config.vh from output directory if it exists
if {[file exists "./output/config.vh"]} {
  add_files -fileset sources_1 "./output/config.vh"
  puts "Including config.vh from ./output/"
}

# Add board-specific constraints
# Auto-select XDC based on the part:
#   35T (CSG324) -> squirrel_35t.xdc (Squirrel/ScreamerM2/LeetDMA)
#   75T (FGG484) -> enigma_x1.xdc   (Enigma X1 / CaptainDMA 75T)
#   100T/200T    -> enigma_x1.xdc   (same pinout as 75T boards)
if {[string match "*35t*" $part]} {
  set xdc_file "./constraints/squirrel_35t.xdc"
} else {
  set xdc_file "./constraints/enigma_x1.xdc"
}

if {[file exists $xdc_file]} {
  add_files -fileset constrs_1 $xdc_file
  puts "Using board constraints: $xdc_file"
} elseif {[file exists "./rtl/constraints.xdc"]} {
  add_files -fileset constrs_1 "./rtl/constraints.xdc"
  puts "Falling back to rtl/constraints.xdc"
} else {
  puts "WARNING: No constraints file found."
  puts "         Build may fail at implementation without pin constraints."
}

update_compile_order -fileset sources_1
set_property top $top [current_fileset]

# Lock the PCIe IP core to preserve manual edits
if {[llength [get_ips pcie_7x_0]] > 0} {
  set_property -name {IP_LOCKED} -value true -objects [get_ips pcie_7x_0]
} else {
  puts "WARNING: pcie_7x_0 IP not found (add the IP before locking)."
}

# Run implementation and emit the bitstream
launch_runs impl_1 -to_step write_bitstream
wait_on_run impl_1

puts "Bitstream generation complete."
