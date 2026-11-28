# Eptakode Perl (PPI) extraction image: Perl, the PPI module, the extractor script and the CLI.
# No project dependencies are needed: PPI parses source without running it.
#   docker build -f docker/Dockerfile --build-arg PERL_VERSION=5.40 -t eptakode-extract-perl:perl5.40 .
ARG PERL_VERSION=5.40
FROM perl:${PERL_VERSION}

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*
RUN cpanm --notest PPI && rm -rf /root/.cpanm \
    && perl -MPPI -e 'print "PPI $PPI::VERSION\n"'

COPY ppi_to_json.pl /opt/eptakode/ppi_to_json.pl
COPY extract/eptakode_extract /opt/eptakode/lib/eptakode_extract
# Files copied from the host keep the host's permissions and extract.sh runs the container as the
# host user, so make everything under /opt/eptakode world-readable.
RUN chmod -R a+rX /opt/eptakode \
 && useradd -m -u 1000 extract && mkdir -p /src /out && chown extract /out
# self-test at image build time, not at the first run
RUN printf 'package T; sub f { my $x = shift; return $x + 1 }\n1;\n' > /tmp/selftest.pl \
 && perl /opt/eptakode/ppi_to_json.pl --input /tmp/selftest.pl --output /tmp/selftest.json --nopretty \
 && grep -q '"roundtrip":true' /tmp/selftest.json && rm /tmp/selftest.*

ENV PYTHONPATH=/opt/eptakode/lib EPTAKODE_EXTRACTOR=/opt/eptakode/ppi_to_json.pl
USER extract
WORKDIR /tmp
ENTRYPOINT ["python3", "-m", "eptakode_extract"]
CMD ["run"]
