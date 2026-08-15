from setuptools import find_packages, setup

setup(
    name="spacer-greeter",
    version="1.0.0",
    description="Spacer - a LightDM greeter written in pure Xlib",
    packages=find_packages(),
    python_requires=">=3.8",
    install_requires=[
        "python-xlib>=0.33",
    ],
    entry_points={
        "console_scripts": [
            "spacer-greeter=spacer.main:main",
        ],
    },
    data_files=[
        ("share/xgreeters", ["data/spacer-greeter.desktop"]),
        ("share/lightdm/lightdm.conf.d", ["data/50-spacer.conf"]),
    ],
)