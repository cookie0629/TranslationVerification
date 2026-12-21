import java.util.Arrays;

/** A Funny array has value semantics. The backing storage never escapes. */
public final class ImmutableIntArray {
    private final int[] data;

    private ImmutableIntArray(int[] owned) {
        data = owned;
    }

    public static ImmutableIntArray of(int... elems) {
        return copyOf(elems);
    }

    public static ImmutableIntArray copyOf(int[] src) {
        return new ImmutableIntArray(src.clone());
    }

    public int length() {
        return data.length;
    }

    public int get(int idx) {
        return data[idx];
    }

    public ImmutableIntArray with(int idx, int value) {
        int[] updated = data.clone();
        updated[idx] = value;
        return new ImmutableIntArray(updated);
    }

    @Override
    public String toString() {
        return Arrays.toString(data);
    }
}
