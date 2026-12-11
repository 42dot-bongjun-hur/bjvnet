#!/bin/sh
# Generated guest network settings. Run after NIC drivers are ready.
set -eu
if ! ifconfig vmx-uplink >/dev/null 2>&1; then
    ifconfig vmx0 name vmx-uplink
fi
ifconfig vmx-uplink inet 198.18.1.1 netmask 255.255.255.255 up
if ! ifconfig vmx-downlink >/dev/null 2>&1; then
    ifconfig vmx1 name vmx-downlink
fi
ifconfig vmx-downlink inet 198.18.2.1 netmask 255.255.255.0 up
route add -host 198.18.0.1 -iface vmx-uplink
route add -host 198.18.0.2 -iface vmx-uplink
ifconfig -a
netstat -rn
echo GUEST_NETWORK_CONFIGURED
