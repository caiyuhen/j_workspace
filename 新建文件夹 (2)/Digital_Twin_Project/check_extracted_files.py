import os

extracted_dir = "extracted_data"

print(f"检查目录: {extracted_dir}")
print("=" * 50)

if os.path.exists(extracted_dir):
    all_files = []
    for f in os.listdir(extracted_dir):
        full_path = os.path.join(extracted_dir, f)
        if os.path.isfile(full_path):
            all_files.append((f, os.path.getsize(full_path)))
    
    print(f"目录中共有 {len(all_files)} 个文件:")
    print()
    
    # 按名称排序
    all_files.sort(key=lambda x: x[0])
    
    for filename, size in all_files:
        is_tmp = filename.startswith('tmp') or filename.startswith('temp')
        prefix = "⚠️ " if is_tmp else "   "
        print(f"{prefix}{filename} ({size} bytes)")
        
        # 如果是tmp文件，显示内容预览
        if is_tmp and filename.endswith('.json'):
            try:
                with open(os.path.join(extracted_dir, filename), 'r', encoding='utf-8') as f:
                    content = f.read()[:200]
                    print(f"     内容预览: {content}...")
            except Exception as e:
                print(f"     读取失败: {e}")
else:
    print("目录不存在")