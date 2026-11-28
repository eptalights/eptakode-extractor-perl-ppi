FROM perl:5.40

RUN cpanm -n PPI

RUN mkdir -p /output

WORKDIR /extractor

ENTRYPOINT ["perl"]
