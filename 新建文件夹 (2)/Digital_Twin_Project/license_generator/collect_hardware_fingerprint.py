"""
MAC Address Collector - MAC地址采集工具
用于采集医院服务器的MAC地址，供生成License时使用

使用方法:
    python collect_hardware_fingerprint.py

将输出的 MAC地址 提供给厂商用于生成License
"""
import uuid


def get_mac_address() -> str:
    """获取MAC地址"""
    try:
        mac = ':'.join(['{:02X}'.format((uuid.getnode() >> elements) & 0xff)
                       for elements in range(0, 2*6, 2)][::-1])
        return mac.upper()
    except Exception as e:
        print(f"获取MAC地址失败: {e}")
    return ""


def main():
    print("="*60)
    print("MAC地址采集工具")
    print("="*60)
    print()

    mac_address = get_mac_address()

    if mac_address:
        print("MAC地址:")
        print(f"  {mac_address}")
        print()
        print("="*60)
        print("请将上面的 MAC地址 提供给厂商用于生成License")
        print("="*60)
    else:
        print("无法获取MAC地址，请检查网络连接")


if __name__ == "__main__":
    main()
