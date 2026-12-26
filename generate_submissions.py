
import random
import sys
from datetime import datetime, timedelta, timezone

from db.config import create_session_factory
from db.models import Base, Submission
from db.repository import AntiplagiarismRepository

TEMPLATES = [
    'if __name__ == "__main__":',
    'main()',
    '[int(i) for i in int(input())]',
    'for i in range(x):',
    'for j in range(y):',
    'print(arr[x][y])',
]

BASE_BLOCKS = [
    'lines = [line.strip() for line in sys.stdin]',
    'rows = [r.strip() for r in sys.stdin]',
    'for line in lines:',
    'for l in rows:',
    '    print(len(line))',
    '    print(len(r))',
    '    print(line)',
    '    print(r)',
    'arr = list(map(int, input().split()))',
    'n = int(input())',
    'for i in range(n):',
    '    s += arr[i]',
    '    if s > 0:',
    '        print(s)',
    'def solve(a, b):',
    '    return a + b',
    'x = int(input())',
    'y = int(input())',
    'print(x * y)',
    'for k in range(10):',
    '    print(k)',
]


def random_code(rng: random.Random, variant: int) -> str:
    n_lines = rng.randint(4, 8)
    chosen = rng.sample(BASE_BLOCKS, min(n_lines, len(BASE_BLOCKS)))
    if variant % 3 == 0:
        chosen = BASE_BLOCKS[:4] + chosen
    code_lines = []
    for line in chosen:
        code_lines.append(line)
        if rng.random() < 0.2:
            code_lines[-1] = code_lines[-1] + "  # случайный комментарий"
    if rng.random() < 0.3:
        code_lines.append("if __name__ == \"__main__\":")
        code_lines.append("    main()")
    return "\n".join(code_lines) + "\n"


def main(count: int) -> None:
    print(f"Генерация {count} случайных решений...")
    session_factory = create_session_factory(echo=False)
    repo = AntiplagiarismRepository(session_factory)

    engine = session_factory.kw["bind"]
    Base.metadata.create_all(bind=engine)
    repo.ensure_language("python", "Python")
    repo.ensure_language("cpp", "C++")

    users = []
    for i in range(5):
        try:
            users.append(repo.register_user(f"gen_user_{i}", f"gen_user_{i}@mail.ru", "hash"))
        except Exception:
            # уже существует — найдём
            u = repo.get_user_by_username(f"gen_user_{i}")
            if u:
                users.append(u)
    if not users:
        print("Не удалось создать/найти пользователей")
        sys.exit(1)

    rng = random.Random(42)
    base_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
    created = []

    for idx in range(count):
        user = rng.choice(users)
        language_code = "python" if rng.random() < 0.9 else "cpp"
        if language_code == "cpp":
            source = (
                "int main() {\n"
                "    int x, y;\n"
                "    std::cin >> x >> y;\n"
                "    std::cout << x + y << std::endl;\n"
                "    return 0;\n"
                "}\n"
            )
        else:
            source = random_code(rng, idx)

        uploaded_at = base_time + timedelta(seconds=idx)
        try:
            sub = repo.create_submission(
                user_id=user.id,
                language_code=language_code,
                filename=f"gen_{idx:03d}.py" if language_code == "python" else f"gen_{idx:03d}.cpp",
                source_code=source,
                uploaded_at=uploaded_at,
            )
            created.append(sub)
        except Exception as e:
            print(f"Ошибка создания решения #{idx}: {e}")
            continue

        if (idx + 1) % 50 == 0:
            print(f"Создано {idx + 1} решений...")

    print(f"Всего создано: {len(created)}")

    step = 1 if count <= 100 else 5
    analyzed = 0
    for i, sub in enumerate(created):
        if i % step != 0:
            continue
        try:
            repo.analyze_submission(sub.id)
            analyzed += 1
        except Exception as e:
            print(f"Ошибка анализа решения #{sub.id}: {e}")
        if (i + 1) % 50 == 0:
            print(f"Проанализировано ~{i + 1}...")

    print(f"Анализ выполнен для {analyzed} решений.")
    print("Готово.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Использование: python generate_submissions.py <количество>")
        print("Например: python generate_submissions.py 200")
        sys.exit(1)
    try:
        count = int(sys.argv[1])
    except ValueError:
        print("Количество должно быть числом")
        sys.exit(1)
    if count < 1 or count > 1000:
        print("Число должно быть от 1 до 1000")
        sys.exit(1)
    main(count)