#!/usr/bin/env perl
use v5.20;
use strict;
use warnings;
use PPI;
use JSON::PP ();
use File::Find;
use File::Spec;
use File::Path qw(make_path);
use Getopt::Long;
use Scalar::Util qw(blessed);
use Encode ();

my $input_path;
my $output_path;
my $pattern    = qr/\.(?:pl|pm|t|psgi|cgi)$/i;
my $pretty     = 1;
my $show_help  = 0;
my $label;
our $NODES = 0;

GetOptions(
    'input=s'      => \$input_path,
    'output=s'     => \$output_path,
    'output-dir=s' => \$output_path,
    'pattern=s'    => sub { $pattern = qr/$_[1]/ },
    'pretty!'      => \$pretty,
    'label=s'      => \$label,
    'help'         => \$show_help,
) or die "Invalid options; use --help\n";

if ($show_help) {
    print <<'HELP';
Usage: ppi_to_json.pl [OPTIONS]

Options:
  --input <file|dir>    Perl source file or directory to extract (required unless reading from STDIN)
  --output <file|dir>   Output path:
                          Single file → writes that single JSON file.
                          Directory    → mirrors input tree inside it (each .pl→.json, plus index.json).
                        If omitted, JSON is sent to STDOUT.
  --pattern <regex>     Perl regex to filter files in directory mode (default: \.(pl|pm|t|psgi|cgi)$)
  --label <name>        Name stored in the JSON as the file's path (single-file mode; default: --input)
  --nopretty            Output compact JSON (no whitespace)
  --help                Show this message

When --input is omitted and no positional argument is given, reads Perl source from STDIN.
When --input is a directory, each matching file is extracted to its own JSON file under --output,
replicating the original directory structure.
HELP
    exit 0;
}

$input_path //= shift @ARGV;

# Make STDOUT/STDERR byte-safe for our explicit UTF-8 encoding strategy below.
binmode(STDOUT, ':raw');
binmode(STDERR, ':raw');

if (!$input_path) {
    my $src = do { local $/; binmode(STDIN, ':encoding(UTF-8)'); <STDIN> };
    print encode_json(parse_file_content($src, '<STDIN>'));
    exit 0;
}

if (!-e $input_path) {
    die "Input not found: $input_path\n";
}

if (-d $input_path) {
    my $out_dir = $output_path;
    if (!$out_dir) {
        die "Directory input requires --output to be set\n";
    }
    process_directory($input_path, $pattern, $out_dir);
} else {
    my $result = process_single_file($input_path, $label);
    my $json_str = encode_json($result);

    if ($output_path) {
        my $outfile;
        if (-d $output_path || $output_path =~ m{/$}) {
            make_path($output_path) unless -d $output_path;
            my $basename = (File::Spec->splitpath($input_path))[2];
            $outfile = File::Spec->catfile($output_path, "$basename.json");
        } else {
            my ($vol, $dir) = File::Spec->splitpath($output_path);
            make_path($dir) if $dir && !-d $dir;
            $outfile = $output_path;
        }
        write_file($outfile, $json_str);
        # machine-readable summary for eptakode-extract (stdout; JSON goes to the file)
        print "writing to -- $outfile\n";
        printf "RESULT\tstatus=%s\tissues=%d\troundtrip=%d\tencoding=%s\tnodes=%d\n",
            $result->{status}, scalar(@{ $result->{issues} || [] }),
            ($result->{roundtrip} ? 1 : 0), ($result->{encoding} // ''), $NODES;
    } else {
        print $json_str;
    }
    exit 2 if $result->{status} eq 'error';
}

# ────────────────────────────────────────────────────────────────
# Directory processing
# ────────────────────────────────────────────────────────────────

sub process_directory {
    my ($dir, $re, $out_dir) = @_;

    my @files;
    find(
        {
            wanted   => sub {
                return unless -f $_;
                return unless /$re/;
                return if $File::Find::name =~ m{/\.git/|/blib/|/local/};
                push @files, $File::Find::name;
            },
            no_chdir => 0,
        },
        $dir,
    );

    make_path($out_dir) unless -d $out_dir;

    my $success     = 0;
    my $with_issues = 0;
    my $errors      = 0;
    my @entries;

    for my $file (sort @files) {
        my $rel = File::Spec->abs2rel($file, $dir);

        my $res = eval { process_single_file($file) };

        if ($@) {
            $errors++;
            warn "  [ERROR] $rel: $@";
            push @entries, {
                file   => $rel,
                status => 'error',
                error  => "Exception: $@",
            };
            next;
        }

        $res->{file} = $rel;

        # Determine output path: out_dir / relative_path.json
        my $out_file = File::Spec->catfile($out_dir, "$rel.json");
        my ($vol, $out_subdir, $basename) = File::Spec->splitpath($out_file);
        make_path($out_subdir) if $out_subdir && !-d $out_subdir;

        my $json_str = encode_json($res);
        write_file($out_file, $json_str);

        push @entries, {
            file   => $rel,
            status => $res->{status},
        };

        if ($res->{status} eq 'ok') {
            $success++;
            warn "  [OK]    $rel  ->  $out_file";
        }
        elsif ($res->{status} eq 'ok_with_issues') {
            $with_issues++;
            my $issue_summary = join('; ', @{ $res->{issues} || [] });
            warn "  [WARN]  $rel: $issue_summary  ->  $out_file";
        }
        else {
            $errors++;
            warn "  [ERROR] $rel: " . ($res->{error} // 'unknown error');
        }
    }

    my $summary = {
        input       => $dir,
        output_dir  => $out_dir,
        total       => scalar(@entries),
        success     => $success,
        with_issues => $with_issues,
        errors      => $errors,
        files       => \@entries,
    };

    my $index_file = File::Spec->catfile($out_dir, 'index.json');
    write_file($index_file, encode_json($summary));
    print STDERR "Index written to $index_file\n";

    print STDERR sprintf(
        "Done: %d files, %d ok, %d with issues, %d errors\n",
        $summary->{total}, $success, $with_issues, $errors,
    );
}

sub write_file {
    my ($path, $data) = @_;
    open(my $fh, '>:raw', $path) or die "Cannot write $path: $!\n";
    print $fh $data;
    close($fh);
}

# ────────────────────────────────────────────────────────────────
# Single file processing
# ────────────────────────────────────────────────────────────────

sub process_single_file {
    my ($file, $name) = @_;

    open(my $fh, '<:raw', $file) or return {
        status => 'error',
        error  => "Cannot open: $!",
    };
    my $bytes = do { local $/; <$fh> };
    close($fh);

    my ($src, $enc) = decode_source($bytes);
    my $result = parse_file_content($src, $name // $file);
    $result->{file} //= $name // $file;
    $result->{encoding} = $enc;
    return $result;
}

# Perl sources are UTF-8 or (older code) Latin-1. Strict UTF-8 first; anything that is not
# valid UTF-8 is read as Latin-1 so no byte is lost or replaced.
sub decode_source {
    my ($bytes) = @_;
    my $copy = $bytes;
    my $s = eval { Encode::decode('UTF-8', $copy, Encode::FB_CROAK() | Encode::LEAVE_SRC()) };
    return ($s, 'utf-8') if defined $s;
    return (Encode::decode('ISO-8859-1', $bytes), 'latin1');
}

sub parse_file_content {
    my ($src, $label) = @_;

    my $doc = eval { PPI::Document->new(\$src) };

    if ($@) {
        return {
            status => 'error',
            source => $label,
            error  => "PPI parse exception: $@",
        };
    }

    if (!$doc) {
        return {
            status => 'error',
            source => $label,
            error  => PPI::Document::errstr() || 'Unknown PPI parse error',
        };
    }

    my @issues = find_issues($doc);
    $NODES = 0;
    my $tree   = walk_node($doc);

    # PPI is lossless: serialising the tree gives back the source (PPI normalises line endings).
    my $norm = $src;
    $norm =~ s/(?:\015{1,2}\012|\015|\012)/\n/g;
    my $rt = eval { $doc->serialize eq $norm } ? 1 : 0;

    return {
        status   => @issues ? 'ok_with_issues' : 'ok',
        source   => $label,
        roundtrip => $rt ? JSON::PP::true : JSON::PP::false,
        issues   => @issues ? \@issues : undef,
        document => $tree,
    };
}

# ────────────────────────────────────────────────────────────────
# Tree walker — converts PPI::Element → hash
# ────────────────────────────────────────────────────────────────

sub walk_node {
    my ($element) = @_;

    my $node = {};
    $NODES++;

    # ── class ──
    $node->{class} = blessed($element) || ref($element);

    # ── location ──
    my $line = eval { $element->line_number };
    $node->{line}   = $line if defined $line;

    my $col = eval { $element->column_number };
    $node->{column} = $col  if defined $col;

    # ── significance ──
    if ($element->can('significant')) {
        my $sig = eval { $element->significant };
        $node->{significant} = defined $sig ? ($sig ? JSON::PP::true : JSON::PP::false) : JSON::PP::false;
    }

    # ── content ──
    # Only leaf tokens get raw content. PPI::Node's ->content recursively
    # concatenates every descendant's text, which would duplicate the
    # entire subtree's text both here AND in `children` below -- ballooning
    # output size with depth for no benefit, since a subtree's full text
    # can always be reconstructed by concatenating its leaf tokens.
    if ($element->isa('PPI::Token')) {
        my $c = eval { $element->content };
        $node->{content} = $c if defined $c;
    }

    # ── children (PPI::Node only) ──
    if ($element->isa('PPI::Node')) {
        my @kids = eval { $element->children };
        if ($@) {
            $node->{children} = [];
            $node->{_children_error} = "$@";
        } elsif (@kids) {
            $node->{children} = [ map { walk_node($_) } @kids ];
        } else {
            $node->{children} = [];
        }
    }

    return $node;
}

# ────────────────────────────────────────────────────────────────
# PPI issues collector — walks for Unknown tokens and structural problems
# ────────────────────────────────────────────────────────────────

sub find_issues {
    my ($root) = @_;
    my @issues;

    _find_issues($root, \@issues);
    return @issues;
}

sub _find_issues {
    my ($element, $issues) = @_;

    if ($element->isa('PPI::Token::Unknown')) {
        push @$issues, sprintf "line %d col %d: unknown token '%s'",
            ($element->line_number // '?'),
            ($element->column_number // '?'),
            $element->content;
    }

    # Correct class name -- PPI has no PPI::Statement::Unmatched.
    if ($element->isa('PPI::Statement::UnmatchedBrace')) {
        push @$issues, sprintf "line %d col %d: unmatched brace",
            ($element->line_number // '?'),
            ($element->column_number // '?');
    }

    if ($element->isa('PPI::Node')) {
        my @kids = eval { $element->children };
        return unless @kids;
        _find_issues($_, $issues) for @kids;
    }
}

# ────────────────────────────────────────────────────────────────
# JSON encoding
# ────────────────────────────────────────────────────────────────

sub encode_json {
    my ($data) = @_;

    # Source is read as decoded UTF-8 characters (:encoding(UTF-8)), so we
    # do NOT call ->utf8 here -- that flag tells JSON::PP the input is raw
    # bytes to be UTF-8-encoded, which would double-encode already-decoded
    # character strings. We instead print through a :raw filehandle after
    # letting JSON::PP emit a UTF-8 byte string via ->encode with utf8 off
    # is wrong too -- so we explicitly encode the resulting text ourselves.
    my $json = JSON::PP->new
        ->canonical
        ->allow_nonref;

    $json = $pretty ? $json->pretty : $json->pretty(0);

    my $text = $json->encode($data);
    utf8::encode($text) if utf8::is_utf8($text);
    return $text;
}