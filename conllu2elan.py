# ------------------------------------------------------------
# Packages
# ------------------------------------------------------------

from pathlib import Path # for reading files
import pympi # for creating .eaf-files


# ------------------------------------------------------------
# Configuration
# ------------------------------------------------------------

# INPUT AND OUTPUT FILES:
# Python derives the location of the input files
# and where to put the output files
# from the location of the script:
BASE_DIR = Path(__file__).resolve().parent
INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"


# CoNLL-U column indices (zero-based)
# defines a dictionary called CONLLU_TIERS
# telling Python which column of a CoNLL-U line contains
# which piece of linguistic information
# > one functions can go through the lines with a loop

CONLLU_TIERS = {
    "CoNLLU_ID": 0,
    "Lemma": 2,
    "UPOS": 3,
    "XPOS": 4,
    "FEATS": 5,
    "HEAD": 6,
    "DEPREL": 7,
    "DEPS": 8,
    "MISC": 9,
}


# ------------------------------------------------------------
# Read and edit CoNLL-U
# ------------------------------------------------------------

# functions to read and edit the conllu-data


def read_conllu(file_path):
    # """text""" = docstring. It describes what the function does.
    # A docstring is stored as part of the function's documentation
    # and cited later
    """Read a CoNLL-U file while preserving comments and token rows."""
    sentences = []
    current = {"comments": [], "tokens": []}

    with file_path.open("r", encoding="utf-8-sig") as file:
        for line_number, raw_line in enumerate(file, start=1):
            line = raw_line.rstrip("\r\n")

            if not line.strip():
                if current["comments"] or current["tokens"]:
                    sentences.append(current)
                    current = {"comments": [], "tokens": []}

            elif line.startswith("#"):
                current["comments"].append(line)

            else:
                columns = line.split("\t")

                if len(columns) != 10:
                    # RAISE signals an error and
                    # handles it at another level of the program
                    raise ValueError(
                        f"Line {line_number}: expected 10 columns, "
                        f"found {len(columns)}."
                    )

                current["tokens"].append(columns)

    if current["comments"] or current["tokens"]:
        sentences.append(current)

    return sentences


def get_comment(comments, name):
    """Return a comment value, or None if it is missing."""
    prefix = f"# {name} = "

    for comment in comments:
        if comment.startswith(prefix):
            return comment[len(prefix):]

    return None


def set_comment(comments, name, value):
    """Replace or add a comment while preserving other comments."""
    prefix = f"# {name} = "

    for index, comment in enumerate(comments):
        if comment.startswith(prefix):
            comments[index] = f"{prefix}{value}"
            return

    comments.append(f"{prefix}{value}")

# the column MISC contains several pieces of information needed for further processing
def misc_items(misc):
    """Return MISC items as a list."""
    if not misc or misc == "_":
        return []

    return misc.split("|")

# searches for = in order to create later a tier with glosses (Gloss=dog)
def get_misc(misc, key):
    """Return a value from the MISC column."""
    for item in misc_items(misc):
        if item.startswith(f"{key}="):
            return item.split("=", 1)[1]

    return None

# allows changing information in the MISC column
# needed for changing the value of nWord (see below)
def set_misc(misc, key, value):
    """Set a MISC value while preserving other items."""
    items = misc_items(misc)
    result = []
    replaced = False

    for item in items:
        if item.startswith(f"{key}="):
            if not replaced:
                result.append(f"{key}={value}")
                replaced = True
        else:
            result.append(item)

    if not replaced:
        result.append(f"{key}={value}")

    return "|".join(result) if result else "_"


# ------------------------------------------------------------
# Correct missing nWord values in the files
# ------------------------------------------------------------

# see Word Document for specifications on rules

def correct_nword(sentences):
    """Infer missing nWord values from FORM and neighboring tokens."""
    corrections = []

    for sentence_number, sentence in enumerate(sentences, start=1):
        tokens = sentence["tokens"]

        for index, token in enumerate(tokens):
            # Keep existing nWord values unchanged:
            if get_misc(token[9], "nWord") is not None:
                continue

            if index == 0:
                raise ValueError(
                    f"Cannot infer nWord in sentence {sentence_number}, "
                    f"token {token[0]} ({token[1]}): "
                    "the first token has no nWord."
                )

            previous = get_misc(tokens[index - 1][9], "nWord")

            if previous is None or not previous.isdigit():
                raise ValueError(
                    f"Cannot infer nWord in sentence {sentence_number}, "
                    f"token {token[0]} ({token[1]}): "
                    "the previous token has no numeric nWord."
                )

            # Morphemes beginning with a boundary marker belong
            # to the preceding word.
            if token[1].startswith(("-", "=")):
                new_number = int(previous)

                token[9] = set_misc(
                    token[9], "nWord", str(new_number)
                )

            # A missing nWord without a leading boundary marker
            # is treated as a new word.
            else:
                new_number = int(previous) + 1

                token[9] = set_misc(
                    token[9], "nWord", str(new_number)
                )

                # Shift existing later word numbers to make room.
                # This is done only within the current sentence.
                for later in tokens[index + 1:]:
                    value = get_misc(later[9], "nWord")

                    if (
                        value is not None
                        and value.isdigit()
                        and int(value) >= new_number
                    ):
                        later[9] = set_misc(
                            later[9],
                            "nWord",
                            str(int(value) + 1)
                        )

            corrections.append(
                (
                    sentence_number,
                    token[0],
                    token[1],
                    str(new_number)
                )
            )

    return corrections


# ------------------------------------------------------------
# Correct (delete) hyphens in the text line
# ------------------------------------------------------------

# see Word document (corrections)

def clean_form(form):
    """Remove morpheme-boundary hyphens and equals signs."""
    return form.replace("-", "").replace("=", "")

def reconstruct_text(tokens, sentence_number):
    # rebuilds the sentence by using nWord of tokens
    """Rebuild plain text by grouping tokens with the same nWord."""
    groups = {}

    for token in tokens:
        # Word number/nWord from the MISC column
        nword = get_misc(token[9], "nWord")

        if nword is None:
            raise ValueError(
                f"Missing nWord in sentence {sentence_number}, "
                f"token {token[0]} ({token[1]})."
            )

        groups.setdefault(nword, []).append(token)

    words = [
        "".join(clean_form(token[1]) for token in group)
        for group in groups.values()
    ]

    words = [word for word in words if word] # only strings that are not empty

    # spacing before and after punctuaction marks
    no_space_before = set(".,!?;:%)]}»”’")
    no_space_after = set("([{«“‘")

    text = ""

    for word in words:
        if not text:
            text = word
        elif (
            word[0] in no_space_before
            or text[-1] in no_space_after
        ):
            text += word
        else:
            text += " " + word

    return text

# ------------------------------------------------------------
# create corrected conllu-files in the folder "output"
# ------------------------------------------------------------

def write_conllu(sentences, output_file):
    """Write the corrected file without modifying the source."""
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with output_file.open(
        "w", encoding="utf-8", newline="\n"
    ) as file:
        for sentence in sentences:
            for comment in sentence["comments"]:
                file.write(comment + "\n")

            for token in sentence["tokens"]:
                file.write("\t".join(token) + "\n")

            file.write("\n")


# ------------------------------------------------------------
# Parse CoNLL-U for ELAN
# ------------------------------------------------------------

def parse_conllu_for_eaf(file_path):
    """Parse the corrected file into dictionaries for ELAN."""
    # sentences	List = Stores all the sentences
    # comments	Dictionary = Stores metadata for the current sentence
    # as key-value pairs, e.g., sent_id, translation
    # tokens List =	Stores token rows for the current sentence
    sentences = []
    comments = {}
    tokens = []

    with file_path.open("r", encoding="utf-8-sig") as file:
        # WITH ensures the file is closed automatically afterward
        for raw_line in file: # loops through the file one line at a time
            line = raw_line.rstrip("\r\n") # removes the line ending

            # detecting the end of a sentence (bank line)
            if not line.strip():
                # If comments or tokens contains data,
                # the function saves a dictionary containing both
                if comments or tokens:
                    sentences.append({
                        "comments": comments,
                        "tokens": tokens
                    })
                    # resetting the variables for the next sentence:
                    comments, tokens = {}, []

            # Reading comments as key-value pairs:
            elif line.startswith("#"): # line starts with # > comment, no token
                if "=" in line:
                    key, value = line[1:].split("=", 1) # this removes the leading hash
                    # and splits at the first equal sign
                    # Removes unnecessary whitespace and
                    # stores the result in a dictionary:
                    comments[key.strip()] = value.strip()

            else:
                # separates the row at tab characters,
                # producing a list of column values (conllu-columns)
                columns = line.split("\t")

                if len(columns) != 10:
                # checks the number of columns and#
                # raises an error if there isn't the expected number of conllu-columns
                    raise ValueError(
                        f"Expected 10 CoNLL-U columns: {line}"
                    )

                # Ignore multiword-token and empty-node rows:
                if "-" not in columns[0] and "." not in columns[0]:
                    tokens.append(columns)

    # saving the final sentence in a dictionary:
    # the function returns the list of sentence dictionaries
    # to the code that called it
    # sentences = parse_conllu_for_eaf(file_path)
    if comments or tokens:
        sentences.append({
            "comments": comments,
            "tokens": tokens
        })

    return sentences

# EXTRACT TIME CODES for time alignment later in ELAN:
# times codes are stored in the conllu-file like this:
# sent_timecode = 270, 10480

def parse_time(value, sentence_number):
    """Parse sentence start and end times in milliseconds."""
    # checks whether value is empty or otherwise evaluates to false:
    if not value:
        raise ValueError(
            f"Sentence {sentence_number} has no sent_timecode."
        )

    parts = value.split(",") # splits a string wherever it finds a comma
    # result, e.g., parts = ["1250", "3400"]

    # checks that there are exactly two strings in the list parts:
    if len(parts) != 2:
        raise ValueError(
            f"Invalid sent_timecode in sentence {sentence_number}: "
            f"{value}"
        )
    # converts the strings into integers:
    try:
        start = int(parts[0].strip())
        end = int(parts[1].strip())

    # checks whether time code is really numbers:
    except ValueError as error:
        raise ValueError(
            f"Non-numeric sent_timecode in sentence "
            f"{sentence_number}: {value}"
        ) from error

    # checks whether time code makes sense:
    if start < 0 or end <= start:
        raise ValueError(
            f"Invalid time interval in sentence "
            f"{sentence_number}: {value}"
        )

    return start, end


# ------------------------------------------------------------
# Create ELAN annotations
# ------------------------------------------------------------

# functions here come from the pympi-ling library
# eaf. = a dictionary containing the different tiers

def annotation_id(eaf, tier_name):
    """Return the latest annotation ID on a tier."""
    return next(reversed(eaf.tiers[tier_name][0]))


def add_ref(eaf, tier_name, parent_id, value, previous_id=None):
    """Add an annotation linked to a parent annotation."""
    ann_id = eaf.generate_annotation_id()
    eaf.annotations[ann_id] = tier_name

    eaf.tiers[tier_name][1][ann_id] = (
        parent_id, value, previous_id, None
    )

    return ann_id


def add_ref_tier(eaf, tier_name, linguistic_type, parent_tier):
    """Create a reference tier with the specified parent."""
    eaf.add_tier(
        tier_id=tier_name,
        ling=linguistic_type,
        parent=parent_tier
    )


def create_eaf(sentences, output_file):
    """Create ELAN using sentence-level timecodes only."""
    eaf = pympi.Elan.Eaf()

    eaf.add_linguistic_type(
        "Sentence_Type",
        timealignable=True
    )

    eaf.add_linguistic_type(
        "Association_Type",
        constraints="Symbolic_Association",
        timealignable=False
    )

    eaf.add_linguistic_type(
        "Subdivision_Type",
        constraints="Symbolic_Subdivision",
        timealignable=False
    )

    eaf.remove_tier("default")

    eaf.add_tier(
        tier_id="Sentence",
        ling="Sentence_Type"
    )

    for tier in (
        "Sentence_ID",
        "Translation_English",
        "Translation_Spanish"
    ):
        add_ref_tier(
            eaf, tier, "Association_Type", "Sentence"
        )

    add_ref_tier(
        eaf, "Word", "Subdivision_Type", "Sentence"
    )

    add_ref_tier(
        eaf, "Morpheme", "Subdivision_Type", "Word"
    )

    # Gloss is copied from conllu-conlumn MISC
    # MISC itself remains unchanged.
    add_ref_tier(
        eaf, "Gloss", "Association_Type", "Morpheme"
    )

    for tier in CONLLU_TIERS:
        add_ref_tier(
            eaf, tier, "Association_Type", "Morpheme"
        )

    total_words = 0
    total_morphemes = 0

    for sentence_number, sentence in enumerate(sentences, start=1):
        comments = sentence["comments"]
        tokens = sentence["tokens"]

        sentence_text = comments.get("text", "")

        if not sentence_text:
            raise ValueError(
                f"Sentence {sentence_number} has no # text comment."
            )

        start, end = parse_time(
            comments.get("sent_timecode"), sentence_number
        )

        eaf.add_annotation(
            "Sentence", start, end, sentence_text
        )

        sentence_ann_id = annotation_id(eaf, "Sentence")

        add_ref(
            eaf, "Sentence_ID", sentence_ann_id,
            comments.get("sent_id", "")
        )

        add_ref(
            eaf, "Translation_English", sentence_ann_id,
            comments.get("text_en", "")
        )

        add_ref(
            eaf, "Translation_Spanish", sentence_ann_id,
            comments.get("text_phrase-gls-es", "")
        )

        groups = {}

        for token in tokens:
            nword = get_misc(token[9], "nWord")

            if nword is None:
                raise ValueError(
                    f"Missing nWord in sentence {sentence_number}, "
                    f"token {token[0]}."
                )

            groups.setdefault(nword, []).append(token)

        previous_word_id = None

        for group in groups.values():
            # The Word tier has no morpheme-boundary markers.
            word_text = "".join(
                clean_form(token[1]) for token in group
            )

            word_id = add_ref(
                eaf, "Word", sentence_ann_id,
                word_text, previous_word_id
            )

            previous_word_id = word_id
            total_words += 1

            previous_morpheme_id = None

            for token in group:
                morpheme_id = add_ref(
                    eaf, "Morpheme", word_id,
                    token[1], previous_morpheme_id
                )

                previous_morpheme_id = morpheme_id
                total_morphemes += 1

                # Extract Gloss=... without changing the MISC column.
                gloss = get_misc(token[9], "Gloss") or ""

                add_ref(
                    eaf, "Gloss", morpheme_id, gloss
                )

                for tier_name, column_index in CONLLU_TIERS.items():
                    add_ref(
                        eaf, tier_name,
                        morpheme_id,
                        token[column_index]
                    )

    output_file.parent.mkdir(parents=True, exist_ok=True)

    eaf.to_file(file_path=str(output_file))

    return len(sentences), total_words, total_morphemes


# ------------------------------------------------------------
# Process one file
# ------------------------------------------------------------

# main workflow for processing one CoNLL-U file from beginning to end
# brings together several of the functions shown above
# and creates a corrected conllu-file which will be saved in the output folder
# and also the ELAN-file which will also be saved in the same folder

def process_file(original_file):
    """Correct one CoNLL-U file and create its ELAN file."""
    corrected_file = (
        OUTPUT_DIR / f"{original_file.stem}_corrected.conllu" # conllu-file
    )

    elan_file = OUTPUT_DIR / f"{original_file.stem}.eaf" # ELAN-file

    sentences = read_conllu(original_file)

    # error managing:
    if not sentences:
        raise ValueError("The CoNLL-U file contains no sentences.")

    # Apply the same general correction rules to every file
    corrections = correct_nword(sentences)

    # CORRECTIONS TO THE ORIGINAL FILE:
    # Reconstruct # text from nWord groups:
    for number, sentence in enumerate(sentences, start=1):
        set_comment(
            sentence["comments"],
            "text",
            reconstruct_text(sentence["tokens"], number)
        )

    # Save corrected CoNLL-U without changing the input file
    write_conllu(sentences, corrected_file)

    # Parsing the corrected file for ELAN and 
    # convert the corrected file to ELAN
    sentences_for_eaf = parse_conllu_for_eaf(corrected_file)

    sentence_count, word_count, morpheme_count = create_eaf(
        sentences_for_eaf, elan_file
    )

    # Printing the output paths and number of corrections
    # for manual inspection:
    print("\n" + "=" * 60)
    print(f"Processed: {original_file.name}")
    print("=" * 60)
    print(f"Corrected CoNLL-U: {corrected_file}")
    print(f"ELAN file:         {elan_file}")
    print(f"nWord corrections: {len(corrections)}")

    for number, token_id, form, nword in corrections:
        print(
            f"  Sentence {number}, token {token_id} "
            f"({form}) -> nWord={nword}"
        )

    print(f"Sentences: {sentence_count}")
    print(f"Words:     {word_count}")
    print(f"Morphemes: {morpheme_count}")


# ------------------------------------------------------------
# Process all files in input
# ------------------------------------------------------------

# central function that starts and coordinates the program:
def main():
    """Process every CoNLL-U file in input and save results to output."""
    if not INPUT_DIR.exists():
        raise FileNotFoundError(
            f"Input folder not found: {INPUT_DIR}"
        )

    input_files = sorted(
        path for path in INPUT_DIR.glob("*.conllu")
        # searches for paths matching a filename pattern
        if not path.name.endswith("_corrected.conllu")
        # checks whether that filename ends with the specified text
    )

    if not input_files:
        print(f"No .conllu files found in {INPUT_DIR}")
        return

    # creates the output directory if it does not already exist:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Found {len(input_files)} CoNLL-U file(s) in {INPUT_DIR}")

    # count how many files are processed successfully and how many fail
    # initially zero, because no files have been processed yet
    successful = 0
    failed = 0

    # PROCESS EVERY FILE:
    for original_file in input_files:
        try:
            # CALLING OF THE FUNCTION, CONVERSION IS DONE HERE:
            process_file(original_file) # conversion
            successful += 1 # success counter increases by one

        except (OSError, ValueError, KeyError) as error:
            failed += 1 # failed counter increases by one

            print("\n" + "!" * 60)
            print(f"FAILED: {original_file.name}")
            print(f"Reason: {error}")
            print(
                "This file was skipped; the script will continue "
                "with the next file."
            )
    # printing the results:
    print("\n" + "=" * 60)
    print("BATCH SUMMARY")
    print("=" * 60)
    print(f"Successful: {successful}")
    print(f"Failed:     {failed}")
    print("Original files in input were not modified.")
    print("Token-level AlignBegin and AlignEnd values were ignored.")
    print("Only sentence-level sent_timecode values were used.")


# If you run conllu2elan.py directly: 
# __name__ == "__main__" is True, 
# so Python calls main() and 
# the conversion process starts.
# If another Python file imports conllu2elan.py:
# the condition is normally False,
# so Python skips the if block.
# The conversion process does not start automatically.
# The functions, however, are still available

if __name__ == "__main__":
    try:
        main()
    except FileNotFoundError as error:
        print(f"File not found: {error}")
    except ValueError as error:
        print(f"Invalid CoNLL-U data: {error}")
