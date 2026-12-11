"""T02-17 and T02-18: java and csharp profiles behind their flags (AC-M02-01, commands)."""

import pytest

from factory.sandbox.commands import CommandBuilder, Target, image_for

DOCKER = Target(work="/work", out="/out", pathsep=":", shell="sh")


@pytest.mark.parametrize(("repo", "expected"), [
    ("java_maven", "java"), ("java_gradle", "java"), ("csharp_sln", "csharp")])
def test_ac_m02_01_detected_when_flags_on(all_flags_registry, fixtures_dir, repo, expected):
    assert all_flags_registry.detect(fixtures_dir / "detect" / repo).id == expected


@pytest.mark.parametrize(("repo", "fallback"), [
    ("java_maven", "node"),       # the Maven repo also has a package.json
    ("java_gradle", None), ("csharp_sln", None)])
def test_ac_m02_01_ignored_when_flags_off(registry, fixtures_dir, repo, fallback):
    found = registry.detect(fixtures_dir / "detect" / repo)
    assert (found.id if found else None) == fallback
    assert not registry.has("java") and not registry.has("csharp")


def test_maven_commands(all_flags_registry, fixtures_dir):
    ws = fixtures_dir / "projects" / "java_pass"
    builder = CommandBuilder(all_flags_registry.get("java"), ws, DOCKER)
    assert image_for(all_flags_registry.get("java"), ws) == "maven:3.9-eclipse-temurin-21"
    assert "dependency:go-offline" in builder.install()
    assert "surefire-junit-platform" in builder.install()
    assert builder.compile() == "mvn -B -q -o -Dmaven.repo.local=/work/.factory/m2 test-compile"
    test = builder.test(["LeaveTest#AC_1_x", "OtherTest"])
    assert " -o " in test.command
    assert test.command.endswith("-Dtest='LeaveTest#AC_1_x,OtherTest'")
    assert test.junit_in_workspace and test.junit_glob == "target/surefire-reports/TEST-*.xml"


def test_gradle_commands(all_flags_registry, fixtures_dir):
    ws = fixtures_dir / "detect" / "java_gradle"
    java = all_flags_registry.get("java")
    builder = CommandBuilder(java, ws, DOCKER)
    assert image_for(java, ws) == "gradle:8.10-jdk21"
    assert builder.compile() == "gradle --offline --no-daemon -q testClasses"
    test = builder.test(["com.acme.LeaveTest", "Other"])
    assert test.command.endswith("--tests com.acme.LeaveTest --tests Other")
    assert test.junit_glob == "build/test-results/test/*.xml"
    assert builder.env()["GRADLE_USER_HOME"] == "/work/.factory/gradle"


def test_csharp_commands(all_flags_registry, fixtures_dir):
    ws = fixtures_dir / "projects" / "csharp_pass"
    builder = CommandBuilder(all_flags_registry.get("csharp"), ws, DOCKER)
    assert builder.install().startswith("dotnet restore")
    assert builder.compile() == "dotnet build --no-restore -nologo -v q"
    test = builder.test(["Leave.Tests.LeaveTests.AC_1", "X"])
    assert "--test-adapter-path:/work/.factory/nuget/junitxml.testlogger" in test.command
    assert '--logger "junit;LogFilePath=/out/junit.xml"' in test.command
    assert test.command.endswith(
        "--filter 'FullyQualifiedName~Leave.Tests.LeaveTests.AC_1|FullyQualifiedName~X'")
    assert builder.env()["NUGET_PACKAGES"] == "/work/.factory/nuget"
