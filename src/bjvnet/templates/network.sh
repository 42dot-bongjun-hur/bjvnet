# Canonical network command sections rendered into the generated network.sh.

# BEGIN NETWORK_SELECT
uplink_nic=$LAB_PORT_ROUTER
peer_nic=$LAB_PORT_PEER
dut_uplink=$LAB_PORT_DUT_UP
if [[ $target == qnx ]]; then
    uplink_nic=$LAB_QNX_TAP_UP
    peer_nic=$LAB_QNX_TAP_DOWN
    dut_uplink=$LAB_QNX_NIC_UP
fi
# 호스트 연결 설정. WSL IP는 이 NIC의 현재 IPv4를 사용한다.
host_nic=$LAB_HOST_NIC
windows_ip=$LAB_WINDOWS_IP
# END NETWORK_SELECT

# BEGIN NETWORK_PREFLIGHT
[[ ! -e $lab/vm.pid && ! -e $lab/monitor.sock ]] || { echo '기존 VM 실행 기록이 있습니다. 기존 환경을 먼저 종료하세요.' >&2; exit 1; }
if ip link show dev "$uplink_nic" >/dev/null 2>&1 || [[ -n $(ip -4 route show exact "$LAB_DUT_IP/32") ]] ||
   [[ -n $(ip -4 route show exact "$LAB_BROADCAST_IP/32") ]]; then
    echo '공통 라우터 NIC 또는 경로가 이미 있습니다. 기존 자원을 변경하지 않습니다.' >&2; exit 1
fi
for ns in "$LAB_NODE_PEER" "$LAB_NODE_LINUX" "$LAB_NODE_QNX"; do
    if ip netns list | grep -Eq "^$ns( |$)"; then
        echo "$ns 이미 존재함. 기존 자원을 확인하고 해당 환경을 먼저 종료하세요." >&2; exit 1
    fi
done
# 공통 진입을 처음부터 준비한다. 기존 호스트 규칙/실행 기록은 덮어쓰지 않는다.
[[ ! -e $lab/forwarding.env ]] || {
    echo '이전 전달 설정이 남아 있습니다. 기존 환경을 먼저 종료하세요.' >&2; exit 1;
}
# BEGIN NETWORK_HOST_ADDRESS
host_ip=$(ip -o -4 addr show dev "$host_nic" | awk '{split($4,a,"/"); print a[1]}')
# END NETWORK_HOST_ADDRESS
[[ -n $host_ip && $host_ip != *$'\n'* ]] || { echo 'host_nic의 IPv4 하나를 확인하세요.' >&2; exit 1; }
ip -4 route get "$windows_ip" | grep -F "dev $host_nic" >/dev/null
for chain in ${LAB_NAT_PREFIX}_FORWARD ${LAB_NAT_PREFIX}_DNAT ${LAB_NAT_PREFIX}_SNAT; do
    if [[ $chain == ${LAB_NAT_PREFIX}_DNAT || $chain == ${LAB_NAT_PREFIX}_SNAT ]]; then table=nat; else table=filter; fi
    if iptables -w 5 -t "$table" -S "$chain" >/dev/null 2>&1; then
        echo "기존 호스트 chain 발견: $chain (변경하지 않음)" >&2; exit 1;
    fi
done
# END NETWORK_PREFLIGHT

# BEGIN NETWORK_APPLY
trap 'status=$?; trap - ERR; flock -u 9; echo "망 준비 실패. 이번 자원을 반환합니다." >&2; "${stop_command[@]}" || true; exit "$status"' ERR
if [[ $target == linux ]]; then dut_node=$LAB_NODE_LINUX; else dut_node=$LAB_NODE_QNX; fi
for ns in "$LAB_NODE_PEER" "$dut_node"; do
    ip netns add "$ns"
    stat -Lc '%d:%i' "/run/netns/$ns" > "$lab/$ns.id"
    ip -n "$ns" link set lo up
done
run_dir="$lab/run-$(date -u +%Y%m%dT%H%M%S)-$$"
mkdir -p "$run_dir"
chmod a+rx "$lab" "$run_dir"
printf '%s\n' "$run_dir" > "$lab/current-run"
printf '%s\n' "$target" > "$run_dir/target"
printf '%s\n' 'host-snat-v3' > "$run_dir/network-layout"
# CONFIGURATION_SNAPSHOT
printf '%s\n' "$root" > "$run_dir/project-root"
printf '%s\n' "${BJVNET_OWNER_TOKEN:-standalone}" > "$run_dir/owner-token"

if [[ $target == linux ]]; then
    # Linux는 WSL↔DUT 상위 / Peer↔DUT 하위를 veth로 직접 연결한다.
    ip link add "$uplink_nic" type veth peer name "$LAB_PORT_DUT_UP" netns "$dut_node"
    cat "/sys/class/net/$uplink_nic/ifindex" > "$lab/uplink.ifindex"
    ip -n "$LAB_NODE_PEER" link add "$peer_nic" type veth peer name "$LAB_PORT_DUT_DOWN" netns "$dut_node"
    ip -n "$dut_node" addr add "$LAB_DUT_IP/$LAB_DUT_PREFIX" dev "$LAB_PORT_DUT_UP"
    ip -n "$dut_node" addr add "$LAB_DUT_PEER_IP/$LAB_DUT_PEER_PREFIX" dev "$LAB_PORT_DUT_DOWN"
    ip -n "$dut_node" link set "$LAB_PORT_DUT_UP" up
    ip -n "$dut_node" link set "$LAB_PORT_DUT_DOWN" up
    ip -n "$dut_node" route add "$LAB_SNAT_IP/32" dev "$LAB_PORT_DUT_UP"
    # 비등록 IP 검사에서 반환 경로 부재를 무응답으로 오인하지 않게 한다.
    ip -n "$dut_node" route add "$LAB_PROBE_IP/32" dev "$LAB_PORT_DUT_UP"
else
    # QEMU가 WSL/Peer 쪽 TAP을 직접 연다. 중간 veth·bridge 없이 두 링크를 분리한다.
    # VM 프로세스는 DUT namespace에 두고, 프로젝트의 QEMU 실행기가 각 TAP의 열린 FD를 전달한다.
    ip tuntap add "$uplink_nic" mode tap
    cat "/sys/class/net/$uplink_nic/ifindex" > "$lab/uplink.ifindex"
    ip netns exec "$LAB_NODE_PEER" ip tuntap add "$peer_nic" mode tap
fi
# 공통 포트·IP는 DUT 종류에 따라 바꾸지 않는다. WSL이 직접 라우팅·SNAT한다.
ip link set "$uplink_nic" alias 'bjvnet upper link'
ip addr add "$LAB_SNAT_IP/$LAB_SNAT_PREFIX" dev "$uplink_nic"
ip addr add "$LAB_PROBE_IP/$LAB_PROBE_PREFIX" dev "$uplink_nic"
ip link set "$uplink_nic" up
ip route add "$LAB_DUT_IP/32" dev "$uplink_nic" src "$LAB_SNAT_IP"
ip route add "$LAB_BROADCAST_IP/32" dev "$uplink_nic" src "$LAB_SNAT_IP"
ip -n "$LAB_NODE_PEER" addr add "$LAB_PEER_IP/$LAB_PEER_PREFIX" dev "$peer_nic"
ip -n "$LAB_NODE_PEER" link set "$peer_nic" up
ip -n "$LAB_NODE_PEER" route add "$LAB_BROADCAST_IP/32" dev "$peer_nic" src "$LAB_PEER_IP"
# Windows는 WSL IP로 접속하고, WSL 클라이언트는 내부 DUT 주소를 사용한다.
# 이후에는 같은 DUT 링크를 사용하며 일반 응답은 원래 요청자에게만 돌아간다.
printf 'host_nic=%q\nhost_ip=%q\nwindows_ip=%q\n' "$host_nic" "$host_ip" "$windows_ip" > "$lab/forwarding.env"
printf 'host_ifindex=%q\nold_host_forward=%q\nold_uplink_forward=%q\n' \
    "$(cat "/sys/class/net/$host_nic/ifindex")" \
    "$(cat "/proc/sys/net/ipv4/conf/$host_nic/forwarding")" \
    "$(cat "/proc/sys/net/ipv4/conf/$uplink_nic/forwarding")" >> "$lab/forwarding.env"
source "$lab/forwarding.env"
iptables -w 5 -t nat -N ${LAB_NAT_PREFIX}_DNAT
touch "$lab/dnat.chain"
iptables -w 5 -t nat -A ${LAB_NAT_PREFIX}_DNAT -p tcp --dport "$LAB_TCP_PORT" -j DNAT --to-destination "$LAB_DUT_IP:$LAB_TCP_PORT"
iptables -w 5 -t nat -A ${LAB_NAT_PREFIX}_DNAT -p udp --dport "$LAB_UDP_PORT" -j DNAT --to-destination "$LAB_DUT_IP:$LAB_UDP_PORT"
iptables -w 5 -N ${LAB_NAT_PREFIX}_FORWARD
touch "$lab/forward.chain"
iptables -w 5 -A ${LAB_NAT_PREFIX}_FORWARD -i "$host_nic" -o "$uplink_nic" -s "$windows_ip" -d "$LAB_DUT_IP" -p tcp --dport "$LAB_TCP_PORT" -m conntrack --ctstate DNAT -j ACCEPT
iptables -w 5 -A ${LAB_NAT_PREFIX}_FORWARD -i "$host_nic" -o "$uplink_nic" -s "$windows_ip" -d "$LAB_DUT_IP" -p udp --dport "$LAB_UDP_PORT" -m conntrack --ctstate DNAT -j ACCEPT
iptables -w 5 -A ${LAB_NAT_PREFIX}_FORWARD -i "$uplink_nic" -o "$host_nic" -s "$LAB_DUT_IP" -d "$windows_ip" -m conntrack --ctstate ESTABLISHED,RELATED --ctorigdst "$host_ip" -j ACCEPT
if [[ $old_host_forward == 0 ]]; then iptables -w 5 -A ${LAB_NAT_PREFIX}_FORWARD -i "$host_nic" -j DROP; fi
if [[ $old_uplink_forward == 0 ]]; then iptables -w 5 -A ${LAB_NAT_PREFIX}_FORWARD -i "$uplink_nic" -j DROP; fi
iptables -w 5 -I FORWARD 1 -j ${LAB_NAT_PREFIX}_FORWARD
touch "$lab/forward.hook"
iptables -w 5 -t nat -I PREROUTING 1 -i "$host_nic" -s "$windows_ip" -d "$host_ip" -j ${LAB_NAT_PREFIX}_DNAT
touch "$lab/dnat.hook"
iptables -w 5 -t nat -N ${LAB_NAT_PREFIX}_SNAT
touch "$lab/snat.chain"
# 일반 클라이언트는 SNAT하고 DUT 링크의 비등록 IP 프로브만 제외한다.
iptables -w 5 -t nat -A ${LAB_NAT_PREFIX}_SNAT ! -s "$LAB_PROBE_IP" -d "$LAB_DUT_IP" -o "$uplink_nic" -j SNAT --to-source "$LAB_SNAT_IP"
iptables -w 5 -t nat -A ${LAB_NAT_PREFIX}_SNAT -o "$host_nic" -s "$LAB_DUT_IP" -d "$windows_ip" -p udp --dport "$LAB_UDP_PORT" -j SNAT --to-source "$host_ip"
iptables -w 5 -t nat -I POSTROUTING 1 -j ${LAB_NAT_PREFIX}_SNAT
touch "$lab/snat.hook"
touch "$lab/forwarding.changed"
printf '1\n' > "/proc/sys/net/ipv4/conf/$host_nic/forwarding"
printf '1\n' > "/proc/sys/net/ipv4/conf/$uplink_nic/forwarding"
# END NETWORK_APPLY

# BEGIN NETWORK_OWNERSHIP
if ip link show dev "$uplink_nic" >/dev/null 2>&1; then
    [[ -f $lab/uplink.ifindex && $(cat "/sys/class/net/$uplink_nic/ifindex") == "$(cat "$lab/uplink.ifindex")" ]] || {
        echo '공통 라우터 NIC 소유 기록 불일치. 변경하지 않습니다.' >&2; exit 1;
    }
fi
# 이번 실행기가 만든 노드만 종료/삭제한다. QNX VM은 열린 WSL/Peer TAP FD를 함께 반환한다.
for ns in "$LAB_NODE_PEER" "$LAB_NODE_LINUX" "$LAB_NODE_QNX"; do
    if ip netns list | grep -Eq "^$ns( |$)"; then
        [[ -f $lab/$ns.id && $(stat -Lc '%d:%i' "/run/netns/$ns") == "$(cat "$lab/$ns.id")" ]] || {
            echo "소유 기록 불일치: $ns (변경하지 않음)" >&2; exit 1;
        }
    fi
done
# END NETWORK_OWNERSHIP

# BEGIN NETWORK_RELEASE
for ns in "$LAB_NODE_PEER" "$LAB_NODE_LINUX" "$LAB_NODE_QNX"; do
    if ip netns list | grep -Eq "^$ns( |$)"; then
        [[ -z $(ip netns pids "$ns") ]] || { echo "$ns 프로세스가 남아 있습니다. 먼저 해당 프로세스를 종료하세요." >&2; exit 1; }
    fi
done
# 시작 시 남긴 소유 표식에 해당하는 호스트 규칙과 forwarding 값만 반환한다.
if [[ -f $lab/forwarding.env ]]; then
    source "$lab/forwarding.env"
    [[ $(cat "/sys/class/net/$host_nic/ifindex") == "$host_ifindex" ]] || {
        echo '호스트 NIC 소유 기록 불일치. 전달 설정을 변경하지 않습니다.' >&2; exit 1;
    }
    if [[ -f $lab/dnat.hook ]]; then
        iptables -w 5 -t nat -D PREROUTING -i "$host_nic" -s "$windows_ip" -d "$host_ip" -j ${LAB_NAT_PREFIX}_DNAT
        rm "$lab/dnat.hook"
    fi
    if [[ -f $lab/dnat.chain ]]; then
        iptables -w 5 -t nat -F ${LAB_NAT_PREFIX}_DNAT
        iptables -w 5 -t nat -X ${LAB_NAT_PREFIX}_DNAT
        rm "$lab/dnat.chain"
    fi
    if [[ -f $lab/snat.hook ]]; then
        iptables -w 5 -t nat -D POSTROUTING -j ${LAB_NAT_PREFIX}_SNAT
        rm "$lab/snat.hook"
    fi
    if [[ -f $lab/snat.chain ]]; then
        iptables -w 5 -t nat -F ${LAB_NAT_PREFIX}_SNAT
        iptables -w 5 -t nat -X ${LAB_NAT_PREFIX}_SNAT
        rm "$lab/snat.chain"
    fi
    if [[ -f $lab/forwarding.changed ]]; then
        printf '%s\n' "$old_host_forward" > "/proc/sys/net/ipv4/conf/$host_nic/forwarding"
        printf '%s\n' "$old_uplink_forward" > "/proc/sys/net/ipv4/conf/$uplink_nic/forwarding"
        rm "$lab/forwarding.changed"
    fi
    if [[ -f $lab/forward.hook ]]; then
        iptables -w 5 -D FORWARD -j ${LAB_NAT_PREFIX}_FORWARD
        rm "$lab/forward.hook"
    fi
    if [[ -f $lab/forward.chain ]]; then
        iptables -w 5 -F ${LAB_NAT_PREFIX}_FORWARD
        iptables -w 5 -X ${LAB_NAT_PREFIX}_FORWARD
        rm "$lab/forward.chain"
    fi
    rm "$lab/forwarding.env"
fi
if ip link show dev "$uplink_nic" >/dev/null 2>&1; then
    ip link del "$uplink_nic"  # 소유한 DUT·broadcast 경로와 Linux veth peer/QNX TAP을 반환한다.
fi
rm -f "$lab/uplink.ifindex"
for ns in "$LAB_NODE_PEER" "$LAB_NODE_LINUX" "$LAB_NODE_QNX"; do
    if ip netns list | grep -Eq "^$ns( |$)"; then ip netns del "$ns"; fi
    rm -f "$lab/$ns.id"
done
# END NETWORK_RELEASE
