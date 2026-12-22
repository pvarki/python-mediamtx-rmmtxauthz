==========
rmmtxauthz
==========

Do HTTP based authz for MediaMTX

Authenticated playback
----------------------

Expose only ``/api/v1/playback/`` on the consuming application's HTTPS host
through the same trusted mTLS ingress as the direct user API. The service
requires a provisioned MediaMTX user. Active users can read all streams under
the current read policy. MediaMTX authorizes playback with the viewer's own
credentials. The browser receives viewer-bound session handles.

Playback requires ``MTLS_TRUST_L5D=true`` and a Linkerd peer listed in
``MTLS_TRUSTED_INGRESS_IDENTITIES``. The ingress must strip client-supplied
identity headers and forward ``Callsign-Valid: true`` with a ``Callsign`` matching
the client certificate CN. Discovery and playback accept the same stream IDs
up to 512 characters, excluding playlist, segment and session suffixes.

* ``GET streams`` lists active stream IDs without credentials.
* ``GET hls/{stream}/index.m3u8`` starts HLS playback with relative media URLs.
* ``POST whep/{stream}/whep`` accepts a complete SDP offer. Delete the
  returned same-origin session URL to stop. ICE media uses WebRTC directly.

The MediaMTX TLS listeners must be reachable over loopback in the same pod.
Their certificate must cover the hostname in ``RMMTX_API_URL``. The integration
uses the configured HLS and WebRTC ports and the deployment's trusted CAs.
The configured control API password must be a non-default secret shared by
all workers. Rotating it invalidates existing playback handles.

The proxy uses the WHEP response's ``ID`` header to stop WebRTC playback
through the MediaMTX control API. MediaMTX 1.22.1 supports this operation.

TLS migration
-------------

Keep TLS 1.2 and classical TLS 1.3 key exchange available while clients are
being verified. Prefer ``X25519MLKEM768`` when the client offers it. Retire
TLS 1.2 once supported publishers and viewers work over TLS 1.3. Retire
classical-only groups once those same clients can publish or play a stream
against a hybrid-only listener. Check RTSPS and RTMPS for the client versions
in use, including TAK clients and camera encoders, and check HTTPS playback
and WebRTC signaling separately. Test SRT publishing with its configured
passphrase independently of the TLS rollout.

TAK ICU and UAS Tool client checks are still pending.

User revocation
---------------

Revocation blocks new requests first. It then uses the MediaMTX control API
to close the user's read and publish sessions. This includes HLS, WebRTC,
RTSP, RTSPS, RTMP, RTMPS, SRT and MoQ. Use MediaMTX 1.22.1 or later.
If the API fails, the account stays revoked. Repeat the revocation request
to retry session cleanup.

Docs address
------------

The guide links of the product description and of the broadcast wizard start
with ``RMMTX_DOCS_BASE_URL`` (default ``https://docs.opendefence.fi``). Set it
in the container environment for a deployment that cannot reach the public
site and has its own copy of the docs. The pages must be at the same paths as
on the public site.


Docker
------

For more controlled deployments and to get rid of "works on my computer" -syndrome, we always
make sure our software works under docker.

It's also a quick way to get started with a standard development environment.

SSH agent forwarding
^^^^^^^^^^^^^^^^^^^^

We need buildkit_::

    export DOCKER_BUILDKIT=1

.. _buildkit: https://docs.docker.com/develop/develop-images/build_enhancements/

And also the exact way for forwarding agent to running instance is different on OSX::

    export DOCKER_SSHAGENT="-v /run/host-services/ssh-auth.sock:/run/host-services/ssh-auth.sock -e SSH_AUTH_SOCK=/run/host-services/ssh-auth.sock"

and Linux::

    export DOCKER_SSHAGENT="-v $SSH_AUTH_SOCK:$SSH_AUTH_SOCK -e SSH_AUTH_SOCK"

Creating a development container
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Build image, create container and start it::

    docker build --ssh default --target devel_shell -t rmmtxauthz:devel_shell .
    docker create --name rmmtxauthz_devel -v "$(pwd)/rune/output/rune.json:/opt/templates/mediamtx.json" -v "$(pwd):/app" -it $(echo $DOCKER_SSHAGENT) rmmtxauthz:devel_shell
    docker start -i rmmtxauthz_devel

pre-commit considerations
^^^^^^^^^^^^^^^^^^^^^^^^^

If working in Docker instead of native env you need to run the pre-commit checks in docker too::

    docker exec -i rmmtxauthz_devel /bin/bash -c "prek install"
    docker exec -i rmmtxauthz_devel /bin/bash -c "prek run --all-files"

You need to have the container running, see above. Or alternatively use the docker run syntax but using
the running container is faster::

    docker run --rm -it -v "$(pwd):/app" rmmtxauthz:devel_shell -c "prek run --all-files"

Test suite
^^^^^^^^^^

You can use the devel shell to run py.test when doing development, for CI use
the "tox" target in the Dockerfile::

    docker build --ssh default --target tox -t rmmtxauthz:tox .
    docker run --rm -it -v "$(pwd):/app" $(echo $DOCKER_SSHAGENT) rmmtxauthz:tox

Production docker
^^^^^^^^^^^^^^^^^

There's a "production" target as well for running the application, remember to change that
architecture tag to arm64 if building on ARM::

    docker build --ssh default --target production -t rmmtxauthz:amd64-latest .
    docker run -it --name rmmtxauthz rmmtxauthz:amd64-latest

Development
-----------

TLDR:

- change to a branch::

    git checkout -b my_branch

- install uv: https://docs.astral.sh/uv/getting-started/installation/
- Install project deps and pre-commit hooks::

    uv sync
    git add uv.lock
    uv run prek install
    uv run prek run --all-files

- Use the project virtual environment::

    source .venv/bin/activate

If you get weird errors about missing packages from prek try running it with "uv run prek".

- Ready to go.

Remember to activate your virtualenv whenever working on the repo, this is needed
because mypy hook uses the "system" python for now (to account for required dependencies).

Running "prek run --all-files" and "py.test -v" regularly during development and
especially before committing will save you some headache.

Versioning
----------

Versioning is handled with bump-my-version_. To increment, use ``bump-my-version bump <patch/minor/major>``.

You can use ``bump-my-version show-bump`` to see how each option would affect the version.

.. _bump-my-version: https://github.com/callowayproject/bump-my-version
