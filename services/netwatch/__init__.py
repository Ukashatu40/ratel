"""The network page's collector (ADR 0014): runs on core-cp, core-up and the voice VM.

Every 30 seconds it reads what the terminal shows (S1 connections, Open5GS metrics, IMS
registrations, calls in progress, the state of services) and posts one report to bss-app. It only
reads: it never changes the network. The standard library only, so it installs by copying.
"""
