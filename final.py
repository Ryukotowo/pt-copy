#!/usr/bin/env python3

import csv
import sys
import urllib3
from getpass import getpass
from io import StringIO

import requests

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def login(base_url, login, password):
    session = requests.Session()
    session.verify = False
    url = f"{base_url.rstrip('/')}/api/v2/Login"
    payload = {"login": login, "password": password}
    try:
        resp = session.post(url, json=payload, timeout=30)
        resp.raise_for_status()
        print("Аутентификация успешна.")
        return session
    except requests.exceptions.RequestException as e:
        print(f"Ошибка аутентификации: {e}", file=sys.stderr)
        if hasattr(e, "response") and e.response:
            print(e.response.text, file=sys.stderr)
        sys.exit(1)


def get_virtual_routers(session, base_url):
    url = f"{base_url.rstrip('/')}/api/v2/ListVirtualRouters"
    payload = {"limit": 100, "offset": 0}
    try:
        resp = session.post(url, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        routers = data.get("virtualRouters", [])
        routers_with_bgp = [r for r in routers if r.get("bgp")]
        return routers_with_bgp
    except requests.exceptions.RequestException as e:
        print(f"Ошибка получения виртуальных роутеров: {e}", file=sys.stderr)
        if hasattr(e, "response") and e.response:
            print(e.response.text, file=sys.stderr)
        sys.exit(1)


def select_virtual_router(routers):
    if not routers:
        print("Нет виртуальных роутеров с BGP.", file=sys.stderr)
        sys.exit(1)

    if len(routers) == 1:
        r = routers[0]
        print(f"Найден один виртуальный роутер: {r.get('name')} (ID={r.get('id')})")
        return r["bgp"]["id"]

    print("\nНайдено несколько виртуальных роутеров с BGP:")
    for idx, r in enumerate(routers):
        name = r.get("name", "Без имени")
        vc = r.get("virtualContext", {})
        vc_name = vc.get("name", "")
        bgp_id = r["bgp"]["id"]
        print(f"{idx+1}. {name} (контекст: {vc_name}) -> BGP ID: {bgp_id}")

    while True:
        choice = input("Введите номер нужного роутера: ").strip()
        if choice == "":
            r = routers[0]
            break
        try:
            num = int(choice) - 1
            if 0 <= num < len(routers):
                r = routers[num]
                break
            else:
                print("Неверный номер.")
        except ValueError:
            print("Введите число.")

    print(f"Выбран роутер: {r.get('name')}, BGP ID: {r['bgp']['id']}")
    return r["bgp"]["id"]


def get_all_device_groups_flat(session, base_url):
    url = f"{base_url.rstrip('/')}/api/v2/GetDeviceGroupsTree"
    try:
        resp = session.post(url, json={}, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        groups = data.get("groups", [])
        flat = []

        def traverse(group, parent_id=None):
            flat.append({
                "id": group["id"],
                "name": group["name"],
                "parent_id": parent_id
            })
            for sub in group.get("subgroups", []):
                traverse(sub, group["id"])

        for g in groups:
            traverse(g)
        return flat
    except requests.exceptions.RequestException as e:
        print(f"Ошибка получения дерева групп: {e}", file=sys.stderr)
        if hasattr(e, "response") and e.response:
            print(e.response.text, file=sys.stderr)
        sys.exit(1)


def select_device_group(groups_flat):
    if not groups_flat:
        print("Нет групп устройств.", file=sys.stderr)
        sys.exit(1)

    if len(groups_flat) == 1:
        g = groups_flat[0]
        print(f"Единственная группа: {g['name']} (ID={g['id']})")
        return g["id"]

    print("\nДоступные группы устройств:")
    for idx, g in enumerate(groups_flat):
        parent = g.get("parent_id", "корневая")
        print(f"{idx+1}. {g['name']} (ID: {g['id']}, родитель: {parent})")

    while True:
        choice = input("Введите номер группы для создания объектов (или Enter для первой): ").strip()
        if choice == "":
            g = groups_flat[0]
            break
        try:
            num = int(choice) - 1
            if 0 <= num < len(groups_flat):
                g = groups_flat[num]
                break
            else:
                print("Неверный номер.")
        except ValueError:
            print("Введите число.")

    print(f"Выбрана группа: {g['name']} (ID={g['id']})")
    return g["id"]


def get_network_objects(session, base_url, device_group_ids):
    objects_by_ip = {}
    for dg_id in device_group_ids:
        url = f"{base_url.rstrip('/')}/api/v2/ListNetworkObjects"
        payload = {
            "limit": 1000,
            "offset": 0,
            "deviceGroupId": dg_id,
            "objectKinds": ["OBJECT_NETWORK_KIND_IPV4_ADDRESS"]
        }
        try:
            resp = session.post(url, json=payload, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            addresses = data.get("addresses", [])
            for addr in addresses:
                ip = addr.get("inet")
                if ip:
                    if ip not in objects_by_ip:
                        objects_by_ip[ip] = addr
        except requests.exceptions.RequestException as e:
            print(f"Предупреждение: не удалось получить объекты для группы {dg_id}: {e}", file=sys.stderr)
    return objects_by_ip


def create_network_object(session, base_url, ip, device_group_id):
    url = f"{base_url.rstrip('/')}/api/v2/CreateNetworkObject"
    payload = {
        "name": f"Local_{ip.replace('/', '_')}",
        "deviceGroupId": device_group_id,
        "value": {
            "inet": {"inet": ip}
        }
    }
    try:
        resp = session.post(url, json=payload, timeout=30)
        resp.raise_for_status()
        result = resp.json()
        obj_id = result.get("id")
        print(f"Создан сетевой объект для IP {ip} (ID: {obj_id})")
        return obj_id
    except requests.exceptions.RequestException as e:
        print(f"Ошибка создания объекта для IP {ip}: {e}", file=sys.stderr)
        if hasattr(e, "response") and e.response:
            print(e.response.text, file=sys.stderr)
        return None


def get_first_bfd_profile(session, base_url):
    url = f"{base_url.rstrip('/')}/api/v2/ListBFDProfiles"
    payload = {"limit": 1, "offset": 0}
    try:
        resp = session.post(url, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        items = data.get("items", [])
        if not items:
            print("Ошибка: нет доступных BFD-профилей. Создайте хотя бы один.", file=sys.stderr)
            sys.exit(1)
        bfd = items[0]
        print(f"Используется BFD-профиль: {bfd.get('name')} (ID: {bfd.get('id')})")
        return bfd["id"]
    except requests.exceptions.RequestException as e:
        print(f"Ошибка получения BFD-профилей: {e}", file=sys.stderr)
        sys.exit(1)


def create_bgp_peer(session, base_url, peer_data):
    url = f"{base_url.rstrip('/')}/api/v2/CreateBGPPeer"
    headers = {"Content-Type": "application/json"}
    try:
        resp = session.post(url, json=peer_data, headers=headers, timeout=30)
        if resp.status_code != 200:
            print(f"Ошибка {resp.status_code}: {resp.text}", file=sys.stderr)
            resp.raise_for_status()
        result = resp.json()
        peer_id = result.get("id")
        print(f"Пир '{peer_data.get('name')}' успешно создан, ID: {peer_id}")
        return peer_id
    except requests.exceptions.RequestException as e:
        print(f"Ошибка создания пира '{peer_data.get('name')}': {e}", file=sys.stderr)
        if hasattr(e, "response") and e.response:
            print(e.response.text, file=sys.stderr)
        return None


def main():
    print("Создание BGP-пиров по CSV")

    base_url = input("Введите URL API в виде https://192.168.1.0: ").strip()
    if not base_url:
        print("URL обязателен.", file=sys.stderr)
        sys.exit(1)

    login_user = input("Введите логин: ").strip()
    if not login_user:
        print("Логин обязателен.", file=sys.stderr)
        sys.exit(1)

    password = getpass("Введите пароль: ")

    try:
        as_number = int(input("Введите AS: ").strip())
    except ValueError:
        print("AS должен быть числом.", file=sys.stderr)
        sys.exit(1)

    csv_path = input("Введите путь к CSV-файлу: ").strip()
    if not csv_path:
        print("Путь к CSV обязателен.", file=sys.stderr)
        sys.exit(1)

    session = login(base_url, login_user, password)

    routers = get_virtual_routers(session, base_url)
    bgp_id = select_virtual_router(routers)

    groups = get_all_device_groups_flat(session, base_url)
    target_device_group_id = select_device_group(groups)

    bfd_profile_id = get_first_bfd_profile(session, base_url)

    all_group_ids = [g["id"] for g in groups]
    print(f"Найдено групп устройств: {len(all_group_ids)}")

    ip_to_object = get_network_objects(session, base_url, all_group_ids)
    print(f"Найдено IPv4-объектов: {len(ip_to_object)}")

    try:
        with open(csv_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except Exception as e:
        print(f"Ошибка чтения файла: {e}", file=sys.stderr)
        sys.exit(1)

    header_index = None
    for i, line in enumerate(lines):
        if line.strip().startswith("iface name"):
            header_index = i
            break

    if header_index is None:
        print("Не найдена строка с заголовками (ожидается 'iface name').", file=sys.stderr)
        sys.exit(1)

    header_line = lines[header_index].strip()
    data_lines = lines[header_index+1:]

    filtered_data_lines = []
    for line in data_lines:
        line = line.strip()
        if not line:
            continue
        filtered_data_lines.append(line)

    if not filtered_data_lines:
        print("Нет данных для обработки после фильтрации.", file=sys.stderr)
        sys.exit(1)

    csv_content = header_line + "\n" + "\n".join(filtered_data_lines)
    reader = csv.DictReader(StringIO(csv_content))
    rows = list(reader)

    print(f"Найдено строк с данными: {len(rows)}")

    base_peer = {
        "bgpId": bgp_id,
        "enabled": True,
        "remoteAs": as_number,
        "weight": 32768,
        "multihop": 1,
        "nextHopSelf": "BGP_NEXT_HOP_SELF_FORCE",
        "sendCommunity": "BGP_SEND_COMMUNITY_BOTH",
        "softReconfiguration": True,
        "maxPrefix": "128000",
        "maxPrefixForce": False,
        "defaultOriginate": False,
        "bfdProfileId": bfd_profile_id,
    }

    created_count = 0

    for row in rows:
        name_base = row.get("iface name", "").strip()
        bl1 = row.get("bl1", "").strip()
        bl2 = row.get("bl2", "").strip()
        fw2 = row.get("fw2", "").strip()

        if not name_base:
            print("Пропускаем строку: пустое имя интерфейса")
            continue
        if not bl1 or not bl2 or not fw2:
            print(f"Пропускаем строку '{name_base}': отсутствуют bl1, bl2 или fw2")
            continue

        local_ip = fw2
        if local_ip not in ip_to_object:
            print(f"Объект для IP {local_ip} не найден. Создаём...")
            obj_id = create_network_object(session, base_url, local_ip, target_device_group_id)
            if obj_id:
                ip_to_object[local_ip] = {"id": obj_id, "inet": local_ip}
            else:
                print(f"Не удалось создать объект для {local_ip}. Пропускаем строку.")
                continue

        peer1 = base_peer.copy()
        peer1["name"] = f"{name_base}_bl1"
        peer1["peerAddress"] = bl1
        peer1["virtualInterfaceIp"] = local_ip
        if create_bgp_peer(session, base_url, peer1):
            created_count += 1

        peer2 = base_peer.copy()
        peer2["name"] = f"{name_base}_bl2"
        peer2["peerAddress"] = bl2
        peer2["virtualInterfaceIp"] = local_ip
        if create_bgp_peer(session, base_url, peer2):
            created_count += 1

    print(f"Обработка завершена. Создано пиров: {created_count}")


if __name__ == "__main__":
    main()