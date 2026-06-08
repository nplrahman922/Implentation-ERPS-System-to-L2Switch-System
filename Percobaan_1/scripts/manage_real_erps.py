#!/usr/bin/env python3
import os
import sys
import yaml
import argparse
from jinja2 import Environment, FileSystemLoader
from netmiko import ConnectHandler, NetmikoTimeoutException, NetmikoAuthenticationException

def get_base_path():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def load_config():
    base_path = get_base_path()
    config_path = os.path.join(base_path, 'configs', 'erps_config.yml')
    with open(config_path, 'r') as f:
        return yaml.safe_load(f)

def generate_config(action, switch_name, config_data):
    base_path = get_base_path()
    template_dir = os.path.join(base_path, 'configs', 'templates')
    
    env = Environment(loader=FileSystemLoader(template_dir))
    
    if action == 'apply':
        template_name = 'sros_erps_apply.j2'
    else:
        template_name = 'sros_erps_remove.j2'
        
    template = env.get_template(template_name)
    
    if switch_name not in config_data['ring']['nodes']:
        print(f"Error: Switch {switch_name} not found in erps_config.yml")
        sys.exit(1)
        
    node_data = config_data['ring']['nodes'][switch_name]
    
    # Template variables
    context = {
        'ring_id': 1,
        'description': f"ERPS Ring for {node_data.get('description', switch_name)}",
        'wtr_time': int(config_data['erps'].get('wtr_time', 10)),
        'primary_port': node_data['primary_port'].replace('ethernet-', ''), # Format untuk SR OS (misal 1/1)
        'rpl_port': node_data.get('rpl_port', 'none').replace('ethernet-', ''),
        'vlan_id': 100, # Default raps-tag vlan
        'role': node_data['role']
    }
    
    rendered_config = template.render(context)
    return rendered_config

def save_config(action, switch_name, rendered_config):
    base_path = get_base_path()
    out_dir = os.path.join(base_path, 'configs', 'generated')
    os.makedirs(out_dir, exist_ok=True)
    
    out_file = os.path.join(out_dir, f"{switch_name}_erps_{action}.cfg")
    with open(out_file, 'w') as f:
        f.write(rendered_config)
        
    print(f"\n[+] Sukses menghasilkan konfigurasi ERPS untuk Router Asli!")
    print(f"[+] File tersimpan di: {out_file}\n")
    print("-" * 50)
    print(rendered_config.strip())
    print("-" * 50)
    
    return out_file

def push_to_router(switch_name, config_data, rendered_config):
    node_data = config_data['ring']['nodes'][switch_name]
    ip = node_data['host']
    creds = config_data['ssh']
    
    print(f"\n[!] Mencoba mendorong konfigurasi ke {switch_name} ({ip})...")
    print("[!] Catatan: Jika router ini adalah Nokia SR Linux (Lab), command ini akan DITOLAK.")
    print("[!] Namun jika ini adalah router Nokia SR OS asli, command akan BERHASIL.\n")
    
    device = {
        'device_type': creds['device_type'],
        'host': ip,
        'username': creds['username'],
        'password': creds['password'],
        'timeout': creds.get('timeout', 10)
    }
    
    try:
        conn = ConnectHandler(**device)
        print(f"[✓] SSH Connected to {ip}")
        
        # Kirim perintah baris per baris karena ini format klasik
        lines = [line.strip() for line in rendered_config.strip().split('\n') if line.strip() and not line.startswith('!')]
        
        # Gunakan send_config_set (akan otomatis error di SR Linux karena tidak kenal 'configure eth-ring')
        output = conn.send_config_set(lines)
        print("\n--- Output dari Router ---")
        print(output)
        print("--------------------------")
        conn.disconnect()
        
    except Exception as e:
        print(f"[X] Koneksi/Eksekusi Gagal: {str(e)}")

def main():
    parser = argparse.ArgumentParser(description="Generate & Push Real ERPS Configuration")
    parser.add_argument('--action', choices=['apply', 'remove'], required=True, help="Pasang atau Lepas ERPS")
    parser.add_argument('--switch', required=True, help="Nama switch (misal: sw-bpn)")
    parser.add_argument('--push', action='store_true', help="Langsung tembakkan konfigurasi ke router via SSH")
    
    args = parser.parse_args()
    
    config_data = load_config()
    rendered_config = generate_config(args.action, args.switch, config_data)
    save_config(args.action, args.switch, rendered_config)
    
    if args.push:
        push_to_router(args.switch, config_data, rendered_config)
    else:
        print("\n[i] Gunakan flag '--push' jika ingin langsung menginjeksi konfigurasi ini ke router.")

if __name__ == '__main__':
    main()
