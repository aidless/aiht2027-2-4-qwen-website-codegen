"""已知坏样例：引用不存在的同级模块且缺关键路由——判定脚本必须检出。"""

import no_such_helper_module


def main():
    print(no_such_helper_module.MESSAGE)


if __name__ == "__main__":
    main()
